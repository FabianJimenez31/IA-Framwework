package harness.security_test

import data.harness.security.verdict
import rego.v1

sha := "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
passed := {"result": "success"}
skipped := {"result": "skipped"}

receipt := {
	"revision": sha, "review": "",
	"jobs": {
		"changes": {"result": "success", "outputs": {
			"backend": "false", "frontend": "false", "any": "false",
			"review": "false", "bootstrap": "false", "revision": sha,
			"need_av": "false", "need_deps": "false", "need_iac": "false",
			"av": "NOT_APPLICABLE", "deps": "NOT_APPLICABLE", "iac": "NOT_APPLICABLE",
			"secrets": "PASSED", "scan_status": "PASSED",
		}},
		"conventions": passed, "backend-tests": skipped, "frontend-tests": skipped,
		"sonar": skipped,
	},
}

code := object.union(receipt, {"jobs": {
	"changes": {"outputs": {"any": "true", "backend": "true"}},
	"backend-tests": passed,
	"sonar": {"result": "success", "outputs": {"verified": "PASSED"}},
}})

test_no_product_lane_required_for_docs if {
	verdict == "APPROVED" with input as receipt
}

test_code_needs_real_sonar_and_tests if {
	verdict == "APPROVED" with input as code
	verdict == "INCOMPLETE" with input as code with input.jobs.sonar as skipped
	verdict == "INCOMPLETE" with input as code with input.jobs.sonar as passed
	verdict == "INCOMPLETE" with input as code with input.jobs.sonar.outputs.verified as "WARN"
	verdict == "BLOCKED" with input as code with input.jobs.sonar.outputs.verified as "FAILED"
	verdict == "INCOMPLETE" with input as code with input.jobs["backend-tests"] as skipped
}

test_wrong_revision_cannot_pass if {
	verdict == "INCOMPLETE" with input as code with input.revision as "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
}

test_missing_receipt_or_secrets_check_not_green if {
	verdict == "INCOMPLETE" with input as {}
	verdict == "INCOMPLETE" with input as receipt with input.jobs.changes.outputs.secrets as "NOT_APPLICABLE"
	verdict == "INCOMPLETE" with input as receipt with input.jobs.changes.result as "cancelled"
	verdict == "INCOMPLETE" with input as receipt with input.jobs.conventions as skipped
}

test_selected_scanners_must_pass if {
	every tool in ["av", "deps", "iac"] {
		required := sprintf("need_%s", [tool])
		scope := object.union(receipt, {"jobs": {"changes": {"outputs": {required: "true"}}}})
		ok := object.union(scope, {"jobs": {"changes": {"outputs": {tool: "PASSED"}}}})
		verdict == "INCOMPLETE" with input as scope
		verdict == "APPROVED" with input as ok
	}
}

test_review_and_bootstrap_require_approval if {
	verdict == "INCOMPLETE" with input as receipt with input.jobs.changes.outputs.review as "true"
	verdict == "INCOMPLETE" with input as receipt with input.jobs.changes.outputs.bootstrap as "true"
	verdict == "APPROVED" with input as receipt with input.jobs.changes.outputs.review as "true" with input.review as "PASSED"
}

test_failures_do_not_become_omissions if {
	verdict == "BLOCKED" with input as receipt with input.jobs.changes.outputs.scan_status as "BLOCKED"
	verdict == "BLOCKED" with input as receipt with input.jobs.conventions.result as "failure"
	verdict == "INCOMPLETE" with input as receipt with input.jobs.changes.outputs.scan_status as "INCOMPLETE"
}
