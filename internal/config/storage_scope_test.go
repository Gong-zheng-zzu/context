package config

import "testing"

func TestExplicitStoragePathAppliesToGovernanceAndSessions(t *testing.T) {
	t.Setenv("STORAGE_PATH", "/validation-storage")
	if getStoragePathDefault() != "/validation-storage" {
		t.Fatal("deployment storage path ignored")
	}
}
