# The GitHub check is required even when an individual tool is out of scope.
package harness.security

import rego.v1

default verdict := "INCOMPLETE"

plan := input.jobs.changes.outputs

valid_tool("false", "NOT_APPLICABLE") := true
valid_tool("true", "PASSED") := true

valid_lane("false", "skipped") := true
valid_lane("true", "success") := true

review_ok if {
	plan.review == "false"
	plan.bootstrap == "false"
}

review_ok if {
	input.review == "PASSED"
	plan.review in {"true", "false"}
	plan.bootstrap in {"true", "false"}
}

sonar_ok if {
	plan.any == "false"
	plan.backend == "false"
	plan.frontend == "false"
	input.jobs.sonar.result == "skipped"
}

sonar_ok if {
	plan.any == "true"
	"true" in [plan.backend, plan.frontend]
	input.jobs.sonar.result == "success"
	input.jobs.sonar.outputs.verified == "PASSED"
}

verdict := "BLOCKED" if {
	plan.scan_status == "BLOCKED"
} else := "BLOCKED" if {
	input.jobs.sonar.outputs.verified == "FAILED"
} else := "BLOCKED" if {
	some job in ["conventions", "backend-tests", "frontend-tests"]
	input.jobs[job].result == "failure"
} else := "APPROVED" if {
	input.jobs.changes.result == "success"
	input.jobs.conventions.result == "success"
	regex.match("^[a-f0-9]{40}$", input.revision)
	plan.revision == input.revision
	plan.scan_status == "PASSED"
	plan.secrets == "PASSED"
	valid_tool(plan.need_av, plan.av)
	valid_tool(plan.need_iac, plan.iac)
	valid_tool(plan.need_deps, plan.deps)
	valid_lane(plan.backend, input.jobs["backend-tests"].result)
	valid_lane(plan.frontend, input.jobs["frontend-tests"].result)
	sonar_ok
	review_ok
}
