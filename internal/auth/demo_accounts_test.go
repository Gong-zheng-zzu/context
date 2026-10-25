package auth

import (
	"reflect"
	"testing"
)

func TestAvailableDemoRoleUsersUsesExplicitAllowlist(t *testing.T) {
	t.Setenv("DEMO_AUTH_PASSWORD", "shared")
	t.Setenv("DEMO_AUTH_CREDENTIALS", "family_001:secret,doctor_wang:secret,private_account:secret")
	t.Setenv("DEMO_AUTH_ROLE_CREDENTIALS", "family_001:secret:family,doctor_wang:secret:doctor,private_account:secret:family")
	if got := AvailableDemoRoleUsers("family"); !reflect.DeepEqual(got, []string{"family_001"}) {
		t.Fatalf("expected only configured public demo identity, got %v", got)
	}
	if err := ValidateRoleCredentials("family_zhang", "shared", "family"); err == nil {
		t.Fatal("discovery must not bypass explicit credential allowlist")
	}
}

func TestAvailableDemoRoleUsersRequiresMatchingRolePassword(t *testing.T) {
	t.Setenv("DEMO_AUTH_CREDENTIALS", "elder_001:secret")
	t.Setenv("DEMO_AUTH_ROLE_CREDENTIALS", "elder_001:different:elder")
	t.Setenv("DEMO_AUTH_PASSWORD", "")
	if got := AvailableDemoRoleUsers("elder"); len(got) != 0 {
		t.Fatalf("inconsistent configuration must not advertise login: %v", got)
	}
}

func TestAvailableDemoRoleUsersSharedAndUnconfigured(t *testing.T) {
	t.Setenv("DEMO_AUTH_CREDENTIALS", "")
	t.Setenv("DEMO_AUTH_ROLE_CREDENTIALS", "")
	t.Setenv("DEMO_AUTH_PASSWORD", "shared")
	if got := AvailableDemoRoleUsers("doctor"); len(got) != 5 || got[0] != "doctor_001" {
		t.Fatalf("expected sorted known demo identities, got %v", got)
	}
	for _, role := range []string{"admin", "evaluator", "invalid"} {
		if got := AvailableDemoRoleUsers(role); len(got) != 0 {
			t.Fatalf("must not enumerate privileged roles: %v", got)
		}
	}
	t.Setenv("DEMO_AUTH_PASSWORD", "")
	if got := AvailableDemoRoleUsers("doctor"); len(got) != 0 {
		t.Fatalf("unconfigured auth must yield no accounts: %v", got)
	}
}
