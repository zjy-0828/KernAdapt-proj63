# Local immutable evidence replay package

This directory is a byte-preserved offline evidence bundle for clock-health-eu-hwait-setup-budget-01, the single completed bounded external H-wait E/U study. It contains 12 raw serial logs and their original per-arm launch, final, setup/work-health audit, audit invocation, stdout and stderr artifacts, plus original plan.json and summary.json. All six fixed pairs completed; all 12 attempts were first attempts. No setup retries were used. No P99 or performance ratios were computed while making this bundle.

## Verify before offline use

Run sha256sum -c SHA256SUMS from this folder, or compare each entry in manifest.json to the relative file under evidence/, including exact byte length. The original plan identifies the frozen runner, ordinary benchmark inputs, setup wrapper and two health parser identities. The setup audit's serial_sha256 is the full immutable serial hash; work_filtered_serial_sha256 is the distinct derived work-audit view hash, not a replacement for the original raw. The evidence files are the actual original bytes, not regenerated logs. This bundle does not attempt a live run or include large boot artifacts or executable code.

## Scope and constraints

The study has external observed-clock/setup/work/function/family/fairness qualifications only. Natural observed TSC and the four expected clockevent identities do not constitute uninterrupted stability proof. Internal cross-family accounting remains UNRESOLVED; the old full validator did not pass this study, and product qualification/promotion are false. Do not retrospectively qualify or pool the two rejected historical runs listed in the manifest. Any eventual P99 review is separately authorized independent offline analysis of the complete fresh six pairs.

## Local-only handling

Original raw serial, plan and launch metadata may identify environment paths or details. Review privacy, licensing and release scope before public or external sharing. No publication, push, code edit, benchmark or virtual machine invocation was performed in creating this local bundle.
