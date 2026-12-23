package gateway

import (
	"encoding/json"
	"go/ast"
	"go/parser"
	"go/token"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"sync"
)

// ASTDependencyGraph models code packages, symbols and call/import dependencies
// parsed with Go's AST. It implements DependencyGraph for PermissionEngine.
type ASTDependencyGraph struct {
	mu          sync.RWMutex
	pkgSymbols  map[string]map[string]bool          // pkgKey → symbol names
	symbolCalls map[string]map[string]bool          // "pkgKey.Symbol" → called "pkgKey2.Other"
	symToPkg    map[string]string                   // "pkgKey.Symbol" → pkgKey
	imports     map[string]map[string]bool          // pkgKey → imported pkgKeys (project internal)
	basenamePkg map[string]string                   // package base name → pkgKey (import resolution)
	fileSymbol  map[string][]string                 // normalized abs file path → symbols defined there
}

func NewASTDependencyGraph() *ASTDependencyGraph {
	return &ASTDependencyGraph{
		pkgSymbols: map[string]map[string]bool{}, symbolCalls: map[string]map[string]bool{},
		symToPkg: map[string]string{}, imports: map[string]map[string]bool{},
		basenamePkg: map[string]string{}, fileSymbol: map[string][]string{},
	}
}

func (g *ASTDependencyGraph) build(filesInfo []parsedGoFile, absRoot string) {
	g.mu.Lock()
	defer g.mu.Unlock()
	for _, f := range filesInfo {
		pkg := f.dir
		if pkg == "." || pkg == "" {
			pkg = "."
		}
		if g.pkgSymbols[pkg] == nil {
			g.pkgSymbols[pkg] = map[string]bool{}
			g.imports[pkg] = map[string]bool{}
			g.basenamePkg[filepath.Base(pkg)] = pkg
			g.basenamePkg[f.pkgName] = pkg
		}
		absFile, _ := filepath.Abs(f.path)
		for _, imp := range f.file.Imports {
			p, _ := strconv.Unquote(imp.Path.Value)
			if target, ok := g.resolveImportPath(p); ok {
				g.imports[pkg][target] = true
			}
		}
		for _, decl := range f.file.Decls {
			fn, ok := decl.(*ast.FuncDecl)
			if !ok || fn.Name == nil {
				continue
			}
			name := fn.Name.Name
			g.pkgSymbols[pkg][name] = true
			g.symToPkg[pkg+"."+name] = pkg
			g.fileSymbol[absFile] = append(g.fileSymbol[absFile], name)
			if fn.Body != nil {
				calls := g.extractCalls(pkg, fn.Body)
				if g.symbolCalls[pkg+"."+name] == nil {
					g.symbolCalls[pkg+"."+name] = map[string]bool{}
				}
				for c := range calls {
					g.symbolCalls[pkg+"."+name][c] = true
				}
			}
		}
	}
}

type parsedGoFile struct {
	path    string
	pkgName string
	dir     string
	file    *ast.File
}

// BuildASTDependencyGraph walks a repository directory and parses Go sources.
func BuildASTDependencyGraph(root string) (*ASTDependencyGraph, error) {
	absRoot, err := filepath.Abs(root)
	if err != nil {
		return nil, err
	}
	g := NewASTDependencyGraph()
	fset := token.NewFileSet()
	var infos []parsedGoFile
	err = filepath.WalkDir(absRoot, func(path string, d os.DirEntry, err error) error {
		if err != nil {
			return nil
		}
		if d.IsDir() {
			switch d.Name() {
			case ".git", "vendor", "node_modules", "testdata":
				return filepath.SkipDir
			}
			return nil
		}
		if !strings.HasSuffix(path, ".go") {
			return nil
		}
		parsed, perr := parser.ParseFile(fset, path, nil, 0)
		if perr != nil {
			return nil
		}
		relDir, _ := filepath.Rel(absRoot, filepath.Dir(path))
		infos = append(infos, parsedGoFile{path: path, pkgName: parsed.Name.Name, dir: filepath.ToSlash(relDir), file: parsed})
		return nil
	})
	if err != nil {
		return nil, err
	}
	g.build(infos, absRoot)
	return g, nil
}

func (g *ASTDependencyGraph) resolveImportPath(importPath string) (string, bool) {
	parts := strings.Split(importPath, "/")
	base := parts[len(parts)-1]
	if target, ok := g.basenamePkg[base]; ok {
		return target, true
	}
	return "", false
}

func (g *ASTDependencyGraph) extractCalls(pkg string, body *ast.BlockStmt) map[string]bool {
	calls := map[string]bool{}
	ast.Inspect(body, func(n ast.Node) bool {
		call, ok := n.(*ast.CallExpr)
		if !ok {
			return true
		}
		switch fun := call.Fun.(type) {
		case *ast.Ident:
			// 同包符号
			if g.pkgSymbols[pkg][fun.Name] {
				calls[pkg+"."+fun.Name] = true
			} else {
				calls[pkg+"."+fun.Name] = true
			}
		case *ast.SelectorExpr:
			if id, ok := fun.X.(*ast.Ident); ok {
				// 跨包选择器：pkgAlias.Method() —— 若 alias 是目录/包基名则绑定到对应包
				if targetPkg, ok := g.basenamePkg[id.Name]; ok {
					calls[targetPkg+"."+fun.Sel.Name] = true
					return true
				}
			}
			calls[pkg+"."+fun.Sel.Name] = true
		}
		return true
	})
	// Filter to known symbols to avoid noise from builtins/stdlib methods with same name
	for key := range calls {
		sym := key[strings.LastIndex(key, ".")+1:]
		pkgKey := strings.TrimSuffix(key, "."+sym)
		if g.pkgSymbols[pkgKey] == nil || !g.pkgSymbols[pkgKey][sym] {
			delete(calls, key)
		}
	}
	return calls
}

// LoadGraphJSON loads a generic dependency graph exported from AST tools or Neo4j.
// Format: {"nodes":[{"id":"pkg.Func","pkg":"pkg","file":"rel/path.go"}], "edges":[{"from":"...","to":"..."}]}
func LoadGraphJSON(path string) (*ASTDependencyGraph, error) {
	raw, err := os.ReadFile(path)
	if err != nil {
		return nil, err
	}
	var data struct {
		Nodes []struct {
			ID   string `json:"id"`
			Pkg  string `json:"pkg"`
			File string `json:"file"`
		} `json:"nodes"`
		Edges []struct {
			From string `json:"from"`
			To   string `json:"to"`
		} `json:"edges"`
	}
	if err := json.Unmarshal(raw, &data); err != nil {
		return nil, err
	}
	g := NewASTDependencyGraph()
	g.mu.Lock()
	defer g.mu.Unlock()
	for _, n := range data.Nodes {
		if g.pkgSymbols[n.Pkg] == nil {
			g.pkgSymbols[n.Pkg] = map[string]bool{}
			g.imports[n.Pkg] = map[string]bool{}
		}
		sym := n.ID[strings.LastIndex(n.ID, ".")+1:]
		g.pkgSymbols[n.Pkg][sym] = true
		g.symToPkg[n.ID] = n.Pkg
		g.basenamePkg[filepath.Base(n.Pkg)] = n.Pkg
		if n.File != "" {
			abs, _ := filepath.Abs(n.File)
			g.fileSymbol[abs] = append(g.fileSymbol[abs], sym)
		}
	}
	for _, e := range data.Edges {
		if g.symbolCalls[e.From] == nil {
			g.symbolCalls[e.From] = map[string]bool{}
		}
		g.symbolCalls[e.From][e.To] = true
	}
	return g, nil
}

// Related estimates dependency closeness D in [0,1] between the resource's
// symbols and symbols referenced by the task.
func (g *ASTDependencyGraph) Related(res ResourceContext, task string) float64 {
	g.mu.RLock()
	defer g.mu.RUnlock()

	// 1. Identify symbols in the resource: explicit symbols + symbols defined in the target file/dir package.
	resourceSyms := map[string]bool{}
	for _, s := range res.Symbols {
		resourceSyms[s] = true
	}
	absPath, _ := filepath.Abs(res.Path)
	if syms, ok := g.fileSymbol[absPath]; ok {
		for _, s := range syms {
			resourceSyms[s] = true
		}
	}
	dir := filepath.ToSlash(filepath.Dir(res.Path))
	if g.pkgSymbols[dir] != nil {
		for s := range g.pkgSymbols[dir] {
			resourceSyms[s] = true
		}
	}
	for s := range resourceSyms {
		if key := g.lookupSymbolKey(s); key != "" {
			resourceSyms[key] = true
		}
	}

	// 2. Symbols mentioned by the task (by function/symbol name).
	taskTokens := tokenizeLower(task)
	taskSyms := map[string]bool{}
	for s := range g.symToPkg {
		parts := strings.Split(s, ".")
		name := strings.ToLower(parts[len(parts)-1])
		if _, mentioned := taskTokens[name]; mentioned {
			taskSyms[s] = true
		}
	}
	if len(resourceSyms) == 0 || len(taskSyms) == 0 {
		// Fall back to package directory adjacency via imports.
		return g.packageAdjacency(resourceSyms, dir, taskTokens)
	}

	// Direct symbol mention = strong dependency on that exact symbol.
	for key := range resourceSyms {
		if taskSyms[key] {
			return 0.95
		}
	}
	// 1-hop caller/callee relation.
	for ts := range taskSyms {
		for called := range g.symbolCalls[ts] {
			if resourceSyms[called] {
				return 0.8
			}
		}
		for caller, callees := range g.symbolCalls {
			if callees[ts] && resourceSyms[caller] {
				return 0.8
			}
		}
	}
	// 2-hop transitive relation.
	for ts := range taskSyms {
		for mid := range g.symbolCalls[ts] {
			for called := range g.symbolCalls[mid] {
				if resourceSyms[called] {
					return 0.55
				}
			}
		}
	}
	// Same package = weak dependency relation.
	for key := range resourceSyms {
		pkg := g.symToPkg[key]
		for ts := range taskSyms {
			if pkg != "" && g.symToPkg[ts] == pkg {
				return 0.35
			}
		}
	}
	return 0.05
}

func (g *ASTDependencyGraph) lookupSymbolKey(name string) string {
	for key := range g.symToPkg {
		if strings.HasSuffix(key, "."+name) {
			return key
		}
	}
	return ""
}

func (g *ASTDependencyGraph) packageAdjacency(resourceSyms map[string]bool, resourceDir string, taskTokens map[string]int) float64 {
	pkgSet := map[string]bool{}
	if resourceDir != "" && g.pkgSymbols[resourceDir] != nil {
		pkgSet[resourceDir] = true
	}
	for key := range resourceSyms {
		if p := g.symToPkg[key]; p != "" {
			pkgSet[p] = true
		}
	}
	for pkg := range pkgSet {
		for _, part := range strings.Split(pkg, "/") {
			if _, ok := taskTokens[strings.ToLower(part)]; ok {
				return 0.5
			}
		}
		for imp := range g.imports[pkg] {
			for _, part := range strings.Split(imp, "/") {
				if _, ok := taskTokens[strings.ToLower(part)]; ok {
					return 0.45
				}
			}
		}
	}
	return 0.05
}
