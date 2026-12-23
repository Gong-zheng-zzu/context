package gateway

import (
	"os"
	"path/filepath"
	"testing"
)

func TestASTDependencyGraphConnectsCallChain(t *testing.T) {
	root := t.TempDir()
	_ = os.WriteFile(filepath.Join(root, "orders.go"), []byte(`package orders
func CreateOrder() { ChargeCard() }
func ChargeCard() {}
func UnusedFeature() {}
`), 0600)
	g, err := BuildASTDependencyGraph(root)
	if err != nil {
		t.Fatal(err)
	}
	// CreateOrder 直接调用 ChargeCard → ChargeCard 依赖度高
	d1 := g.Related(ResourceContext{Path: "orders.go"}, "debug the ChargeCard payment failure")
	if d1 < 0.9 {
		t.Fatalf("expected direct symbol dependency, got %f", d1)
	}
	// CreateOrder 间接调用 ChargeCard（被调方在资源侧）：两跳内相关
	d2 := g.Related(ResourceContext{Path: "orders.go", Symbols: []string{"ChargeCard"}}, "check CreateOrder flow")
	if d2 < 0.5 {
		t.Fatalf("expected call-chain dependency, got %f", d2)
	}
	// 完全无关的符号相关性低
	d3 := g.Related(ResourceContext{Path: "orders.go", Symbols: []string{"UnusedFeature"}}, "completely unrelated ledger export")
	if d3 > 0.4 {
		t.Fatalf("expected low dependency for unrelated symbol, got %f", d3)
	}
}
