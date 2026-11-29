package config

import "testing"

func TestDatabaseConfigAcceptsInjectedEnvironmentWithoutDotenv(t *testing.T) {
	t.Setenv("TIMELINE_STORAGE_ENABLED", "false")
	t.Setenv("KNOWLEDGE_GRAPH_ENABLED", "false")
	t.Setenv("MULTI_DIM_VECTOR_ENABLED", "true")
	t.Setenv("VECTOR_STORE_TYPE", "qdrant")
	cfg, err := LoadDatabaseConfig()
	if err != nil || cfg == nil || !cfg.Vector.Enabled {
		t.Fatalf("environment-only deployment rejected: %#v %v", cfg, err)
	}
	t.Setenv("KNOWLEDGE_GRAPH_ENABLED", "true")
	t.Setenv("NEO4J_URI", "")
	if _, err = LoadDatabaseConfig(); err == nil {
		t.Fatal("enabled graph accepted incomplete config")
	}
	t.Setenv("KNOWLEDGE_GRAPH_ENABLED", "invalid")
	if _, err = LoadDatabaseConfig(); err == nil {
		t.Fatal("invalid flag silently disabled graph")
	}
}
