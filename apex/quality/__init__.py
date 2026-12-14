"""APEX quality layer — accuracy, cost, and compile gates.

This package houses the production-grade quality controls that sit
across every step:

  * step_verdict     — multi-evidence pass/fail aggregation
  * selector_verifier — pre-flight check that a selector is unique +
                       interactable before we click it
  * cost_tracker     — token / USD accounting with budget ceiling
  * compile_check    — javac gate on generated Java before delivery
"""
