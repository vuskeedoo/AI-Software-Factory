package factory.delivery

import rego.v1

default allow := false

allow if {
    input.verified
    input.human
    input.target == "local"
    input.action in {"approve", "changes", "reject", "merge", "dev", "stage", "prod", "rollback", "lesson"}
}

allow if {
    input.verified
    input.human
    input.live_model
    input.target == "github"
    input.action in {"publish", "confirm"}
}

allow if {
    input.verified
    input.human
    input.live_model
    input.target in {"kubernetes", "enterprise"}
    input.action in {"dev", "stage", "prod", "rollback"}
}
