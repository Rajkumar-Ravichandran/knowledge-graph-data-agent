# Static security scan for agent skills

The optional `make skill-security` target scans every source skill directory with
[NVIDIA SkillSpector](https://github.com/NVIDIA/SkillSpector) 2.14.0. It uses static
analysis only. It does not call a language model or need a model API key.

The command needs `uvx` and Python 3.13. It stages each skill in a temporary directory,
then scans each skill as a separate artifact. This avoids changing source files and allows
the scanner to apply exact-fingerprint baselines. The scanner does not support a baseline
for a recursive multi-skill scan.

The gate fails when:

- a skill directory has no regular `SKILL.md` file or contains a symlink;
- a scan is incomplete, has less than 100% coverage, or cannot produce a report;
- the scan reports an active finding;
- either reviewed finding is missing, changes, or creates an extra suppression;
- the baseline or scanner version changes without a reviewed update.

The command also reports nonfatal inspection-ledger caveats. The 2026-12-31 scan reported 70
references outside each skill folder. Some point to project files elsewhere in the package;
others are runtime placeholders such as `$SPA_HOME`. The scanner records each reference as
a caveat. The gate does not hide or count it as resolved.

The baseline in `security/skillspector-baseline-2.14.0.yaml` contains two exact
fingerprints. SkillSpector flags “without asking” in the judge skill's description of report
clarity, and flags “No confirmation” in the stats skill even though the instructions require
an explicit user response. These are context findings. The baseline does not contain
wildcard rules. Any content change that changes a fingerprint makes the gate fail until a
person reviews the new result.

Run the gate with:

```sh
make skill-security
```

This is a static check of the 25 source skill directories and their files. It does not
establish that the whole application or its code is safe. It does not inspect runtime
behavior. A broader scan of the generated plugin on 2026-12-31 reported 122 findings and
97.3% coverage. That result
included code, evaluation fixtures, and documentation, so it needs a separate finding-by-
finding review. It is not used as an installation verdict. The project's normal `make check`
target remains independent of this optional external scanner.
