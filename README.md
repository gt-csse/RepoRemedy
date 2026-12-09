**Project:**
[![License](https://img.shields.io/github/license/gt-csse/RepoRemedy?color=dark-green)](https://github.com/gt-csse/RepoRemedy/blob/master/LICENSE)

**Package:**
[![PyPI - Python Version](https://img.shields.io/pypi/pyversions/RepoRemedy?color=dark-green)](https://pypi.org/project/RepoRemedy/)
[![PyPI - Version](https://img.shields.io/pypi/v/RepoRemedy?color=dark-green)](https://pypi.org/project/RepoRemedy/)
[![PyPI - Downloads](https://img.shields.io/pypi/dm/RepoRemedy)](https://pypistats.org/packages/reporemedy)

**Development:**
[![uv](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/uv/main/assets/badge/v0.json)](https://github.com/astral-sh/uv)
[![ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
[![ty](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ty/main/assets/badge/v0.json)](https://github.com/astral-sh/ty)
[![pytest](https://img.shields.io/badge/pytest-enabled-brightgreen)](https://docs.pytest.org/)
[![CI](https://github.com/gt-csse/RepoRemedy/actions/workflows/CICD.yml/badge.svg)](https://github.com/gt-csse/RepoRemedy/actions/workflows/CICD.yml)
[![Code Coverage](https://img.shields.io/endpoint?url=https://gist.githubusercontent.com/davidbrownell/2f9d770d13e3a148424f374f74d41f4b/raw/RepoRemedy_code_coverage.json)](https://github.com/gt-csse/RepoRemedy/actions)
[![GitHub commit activity](https://img.shields.io/github/commit-activity/y/gt-csse/RepoRemedy?color=dark-green)](https://github.com/gt-csse/RepoRemedy/commits/main/)

<!-- Content above this delimiter will be copied to the generated README.md file. DO NOT REMOVE THIS COMMENT, as it will cause regeneration to fail. -->

## Contents
- [Overview](#overview)
- [Installation](#installation)
- [Development](#development)
- [Additional Information](#additional-information)
- [License](#license)

## Overview
`RepoRemedy` turns a RepoAuditorWeb report into GitHub issues, so that repository maintainers see the requirements that need attention where they already work.

For each requirement in the report:

| Requirement | Existing RepoRemedy issue | Action |
| --- | --- | --- |
| Fails | None | Create an issue describing the failure and how to resolve it. |
| Fails | Open | Comment that it is still failing. |
| Fails | Closed | Reopen it with a comment. |
| Passes | Open | Close it with a comment. |
| Not evaluated (skipped, or missing from the report) | Any | Leave it alone. |

`RepoRemedy` is designed to be run repeatedly, e.g. after each audit:

- **Safe to re-run.** Running the same report again changes nothing.
- **Respects people.** An issue's description is written only when it is created; afterwards `RepoRemedy` only comments, reopens, and closes, so human edits are never overwritten. Issues changed by a person after the report was created are left alone.
- **Shows before it acts.** By default `RepoRemedy` only prints its plan; changes are made only with `--apply`, after confirmation.

`RepoRemedy` manages issues labeled `reporemedy` that carry hidden metadata identifying their requirement. See [docs/design.md](docs/design.md) for details.

### How to use `RepoRemedy`

#### 1. Create a report
Run RepoAuditorWeb against a single repository and save its JSON report (schema v5).

#### 2. Provide a GitHub token
`RepoRemedy` needs a GitHub personal access token (PAT) with **triage** access or higher to the repository. Creating the `reporemedy` label requires **write** access; with triage access, create the label once by hand.

Provide the token through an environment variable or a file (via `--pat` option), never on the command line:

```shell
export REPO_REMEDY_GITHUB_PAT=<token>    # or: --pat <file containing the token>
```

#### 3. Review the plan
```shell
RepoRemedy report.json
```

```
Plan for 'https://github.com/example-org/example-repo' from the RepoAuditorWeb report of 2026-01-02 10:00:00 UTC:
  Create (2):
    GitHub/License
    JOSS/License
  Close (1):
    #2 GitHub/Description
This was a dry run; use --apply to make these changes.
```

#### 4. Apply the changes
```shell
RepoRemedy report.json --apply
```

`RepoRemedy` asks for confirmation once per kind of change (e.g. `Create 2 issue(s)? [y/N]`) and prints the result of each one. Use `--yes` to approve every change without prompting, e.g. in CI.

#### Options

| Option | Description |
| --- | --- |
| `--repo <url>` | GitHub repository to manage. Required when the report audited a local clone or a repository outside github.com, as the PAT is sent to that host; otherwise it must match the report's repository. |
| `--pat <file>` | File containing the GitHub PAT; defaults to the `REPO_REMEDY_GITHUB_PAT` environment variable. |
| `--include-warnings` | Treat warnings as failures. By default warnings are not evaluated, as most mean that a requirement could not be checked. |
| `--apply` | Make the planned changes; without it, only the plan is shown. |
| `--yes` | Approve every change without prompting. |
| `--verbose` | Also list the issues that need no change, and why. |

#### Exit codes

| Code | Meaning |
| --- | --- |
| 0 | Success. |
| 1 | Some changes were skipped because an issue changed during the run; run again. |
| -1 | An error occurred, or a change failed. |

#### Running on a schedule
Don't schedule multiple `RepoRemedy` runs for the same repository at a time (e.g. use a CI concurrency group); concurrent runs may create duplicate issues.

<!-- Content below this delimiter will be copied to the generated README.md file. DO NOT REMOVE THIS COMMENT, as it will cause regeneration to fail. -->

## Installation

| Installation Method | Command |
| --- | --- |
| Via [uv](https://github.com/astral-sh/uv) | `uv add RepoRemedy` |
| Via [pip](https://pip.pypa.io/en/stable/) | `pip install RepoRemedy` |

### Verifying Signed Artifacts
Artifacts are signed and verified using [py-minisign](https://github.com/x13a/py-minisign) and the public key in the file `./minisign_key.pub`.

To verify that an artifact is valid, visit [the latest release](https://github.com/gt-csse/RepoRemedy/releases/latest) and download the `.minisig` signature file that corresponds to the artifact, then run the following command, replacing `<filename>` with the name of the artifact to be verified:

```shell
uv run --with py-minisign python -c "import minisign; minisign.PublicKey.from_file('minisign_key.pub').verify_file('<artifact_filename>'); print('The file has been verified.')"
```

## Development
Please visit [Contributing](https://github.com/gt-csse/RepoRemedy/blob/main/CONTRIBUTING.md) and [Development](https://github.com/gt-csse/RepoRemedy/blob/main/DEVELOPMENT.md) for information on contributing to this project.

## Additional Information
Additional information can be found at these locations.

| Title | Document | Description |
| --- | --- | --- |
| Code of Conduct | [CODE_OF_CONDUCT.md](https://github.com/gt-csse/RepoRemedy/blob/main/CODE_OF_CONDUCT.md) | Information about the norms, rules, and responsibilities we adhere to when participating in this open source community. |
| Contributing | [CONTRIBUTING.md](https://github.com/gt-csse/RepoRemedy/blob/main/CONTRIBUTING.md) | Information about contributing to this project. |
| Development | [DEVELOPMENT.md](https://github.com/gt-csse/RepoRemedy/blob/main/DEVELOPMENT.md) | Information about development activities involved in making changes to this project. |
| Governance | [GOVERNANCE.md](https://github.com/gt-csse/RepoRemedy/blob/main/GOVERNANCE.md) | Information about how this project is governed. |
| Maintainers | [MAINTAINERS.md](https://github.com/gt-csse/RepoRemedy/blob/main/MAINTAINERS.md) | Information about individuals who maintain this project. |
| Security | [SECURITY.md](https://github.com/gt-csse/RepoRemedy/blob/main/SECURITY.md) | Information about how to privately report security issues associated with this project. |

## License
`RepoRemedy` is licensed under the <a href="https://choosealicense.com/licenses/MIT/" target="_blank">MIT</a> license.
