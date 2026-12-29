package factory

import rego.v1

default allow := false

allow if {
    input.action == "prepare_review"
    input.target == "local"
    input.approved == true
    input.tests == true
    input.trivy == true
    input.checkov == true
    input.review == true
}
