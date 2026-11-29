package vectorstore

import (
	"context"
	"encoding/json"
	"github.com/contextkeeper/service/internal/models"
	"net/http"
	"net/http/httptest"
	"testing"
)

func TestAgentQdrantSearchAppliesTenantAndWorkspacePayloadFilters(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		var body struct {
			Filter struct {
				Must []struct {
					Key   string `json:"key"`
					Match struct {
						Value interface{} `json:"value"`
					} `json:"match"`
				} `json:"must"`
			} `json:"filter"`
		}
		if err := json.NewDecoder(r.Body).Decode(&body); err != nil {
			t.Fatal(err)
		}
		got := map[string]interface{}{}
		for _, condition := range body.Filter.Must {
			got[condition.Key] = condition.Match.Value
		}
		for key, want := range map[string]string{"tenant_id": "t", "workspace_id": "w", "user_id": "u", "session_id": "s"} {
			if got[key] != want {
				t.Errorf("%s=%v want %s", key, got[key], want)
			}
		}
		w.Header().Set("Content-Type", "application/json")
		w.Write([]byte(`{"result":[]}`))
	}))
	defer server.Close()
	store := newQdrantTestStore(server.URL)
	_, err := store.SearchByVector(context.Background(), []float32{1, 0}, &models.SearchOptions{UserID: "u", SessionID: "s", Limit: 5, ExtraFilters: map[string]interface{}{"tenant_id": "t", "workspace_id": "w"}})
	if err != nil {
		t.Fatal(err)
	}
}
