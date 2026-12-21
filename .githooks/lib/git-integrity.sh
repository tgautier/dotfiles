#!/usr/bin/env bash
# Shared identity, signature, and exact-tip attestation checks for Git hooks.

readonly GIT_INTEGRITY_ALLOWED_IDENTITIES=(
  "Thomas Gautier <thomas@gautier.gg>"
)

# Commits at and before a set baseline are exempt from the signature audit.
# It is empty: this history's root commit is itself signed, so every pushed
# commit is audited back to the root.
readonly GIT_INTEGRITY_SIGNATURE_BASELINE=""

git_integrity_resolve_mise() {
  local candidate found
  found=$(command -v mise 2>/dev/null || true)
  if [[ -n "$found" ]]; then
    # A relative PATH entry such as zshenv's ./bin yields a relative result,
    # which git_integrity_mise_exec would resolve again after `cd /`.
    [[ "$found" == /* ]] || found="$PWD/$found"
    printf '%s\n' "$found"
    return 0
  fi
  if [[ -n "${HOME:-}" ]]; then
    for candidate in "$HOME/.local/bin/mise" "$HOME/.local/share/mise/bin/mise"; do
      if [[ -x "$candidate" ]]; then
        printf '%s\n' "$candidate"
        return 0
      fi
    done
  fi
  printf '%s\n' "git-integrity: mise not found; add it to PATH or install it under ~/.local/bin" >&2
  return 1
}

# Run a command from the checkout with the tools the checkout's tracked
# config/mise pins on PATH, so the gate finds just and the tools its recipes
# run on a machine whose ~/.config/mise provides none of them. mise resolves
# that environment from /, as setup does: from a directory under $HOME it would
# also load ~/.config/mise/config.toml as a project config, whose pins would
# then override these. Only that mise call sees the override, so the command
# keeps the caller's MISE_GLOBAL_CONFIG_FILE, set or unset. The assignment
# keeps a failing `mise env` fatal: eval of an empty substitution would succeed.
git_integrity_mise_exec() {
  local mise_cmd=$1 root=$2
  shift 2
  local mise_env
  mise_env=$(cd / && MISE_GLOBAL_CONFIG_FILE="$root/config/mise/config.toml" "$mise_cmd" env -s bash) || return
  (eval "$mise_env" && cd "$root" && exec "$@")
}

git_integrity_normalize_identity() {
  local variable=$1 identity
  if ! identity=$(git var "$variable" 2>&1); then
    printf 'git-integrity: Git could not resolve %s: %s\n' "$variable" "$identity" >&2
    return 1
  fi
  printf '%s\n' "$identity" | sed -E 's/[[:space:]][0-9]+[[:space:]][+-][0-9]{4}$//'
}

git_integrity_check_identity() {
  local variable identity expected accepted
  for variable in GIT_AUTHOR_IDENT GIT_COMMITTER_IDENT; do
    identity=$(git_integrity_normalize_identity "$variable") || return 1
    accepted=0
    for expected in "${GIT_INTEGRITY_ALLOWED_IDENTITIES[@]}"; do
      if [[ "$identity" == "$expected" ]]; then
        accepted=1
        break
      fi
    done
    if [[ "$accepted" -ne 1 ]]; then
      printf "pre-commit: %s is '%s'; allowed identities are:\n" "$variable" "$identity" >&2
      printf '  %s\n' "${GIT_INTEGRITY_ALLOWED_IDENTITIES[@]}" >&2
      printf '%s\n' "pre-commit: set the intended Git identity before retrying" >&2
      return 1
    fi
  done
}

git_integrity_is_zero_sha() {
  [[ "$1" =~ ^0+$ ]]
}

git_integrity_has_signature_header() {
  local sha=$1 headers
  if ! headers=$(git cat-file -p "$sha" 2>&1); then
    printf 'pre-push: could not read commit %s: %s\n' "$sha" "$headers" >&2
    return 1
  fi
  # awk reads to the end: exiting at the blank line could leave printf writing
  # into a closed pipe, and under pipefail that SIGPIPE would read as a commit
  # without a signature header.
  printf '%s\n' "$headers" | awk '
    BEGIN { found = 0; body = 0 }
    /^$/ { body = 1 }
    !body && /^gpgsig(-sha256)? / { found = 1 }
    END { exit(found ? 0 : 1) }
  '
}

git_integrity_check_push_signatures() {
  local local_sha=$1 remote_sha=$2 commits sha shallow
  local -a revision_args

  git_integrity_is_zero_sha "$local_sha" && return 0
  if ! git cat-file -e "$local_sha^{commit}" 2>/dev/null; then
    printf 'pre-push: local ref %s is not a readable commit\n' "$local_sha" >&2
    return 1
  fi
  if ! shallow=$(git rev-parse --is-shallow-repository 2>&1); then
    printf 'pre-push: could not inspect repository history: %s\n' "$shallow" >&2
    return 1
  fi
  if [[ "$shallow" == true ]]; then
    printf '%s\n' "pre-push: repository history is shallow; fetch complete history before pushing" >&2
    return 1
  fi
  if [[ "$shallow" != false ]]; then
    printf 'pre-push: unexpected shallow-repository result: %s\n' "$shallow" >&2
    return 1
  fi

  if [[ -n "$GIT_INTEGRITY_SIGNATURE_BASELINE" ]]; then
    if ! git cat-file -e "$GIT_INTEGRITY_SIGNATURE_BASELINE^{commit}" 2>/dev/null; then
      printf 'pre-push: signature baseline %s is unavailable; fetch complete main history\n' "$GIT_INTEGRITY_SIGNATURE_BASELINE" >&2
      return 1
    fi
    if ! git merge-base --is-ancestor "$GIT_INTEGRITY_SIGNATURE_BASELINE" "$local_sha"; then
      printf 'pre-push: branch does not descend from signature baseline %s\n' "$GIT_INTEGRITY_SIGNATURE_BASELINE" >&2
      return 1
    fi
  fi

  if ! git_integrity_is_zero_sha "$remote_sha"; then
    if ! git cat-file -e "$remote_sha^{commit}" 2>/dev/null; then
      printf 'pre-push: remote tip %s is unavailable locally; fetch before pushing\n' "$remote_sha" >&2
      return 1
    fi
  fi

  # Audit the complete enforced ancestry for every update. A remote-relative
  # range is empty during a backward force-push and would let an unsigned local
  # ancestor bypass validation. A set baseline and its ancestors remain
  # deliberately exempt; an empty baseline exempts nothing.
  if [[ -n "$GIT_INTEGRITY_SIGNATURE_BASELINE" ]]; then
    revision_args=("$GIT_INTEGRITY_SIGNATURE_BASELINE..$local_sha")
  else
    revision_args=("$local_sha")
  fi

  if ! commits=$(git rev-list "${revision_args[@]}" 2>&1); then
    printf 'pre-push: could not enumerate pushed ancestry %s: %s\n' "${revision_args[*]}" "$commits" >&2
    return 1
  fi
  while IFS= read -r sha; do
    [[ -n "$sha" ]] || continue
    if ! git_integrity_has_signature_header "$sha"; then
      printf 'pre-push: commit %s has no Git signature header; repair signing and recreate the commit before pushing\n' "$sha" >&2
      return 1
    fi
  done <<<"$commits"
}

# Refuse a push whose history reaches a root commit that main on the remote
# does not. A checkout that still holds a replaced history would otherwise
# upload all of it with its first push, alone or merged into the new main. The remote's main is read from the remote itself, because
# a local remote-tracking ref may still name the replaced history. Git commands
# here read /dev/null so they cannot consume the hook's ref list on stdin.
git_integrity_check_shared_history() {
  local local_sha=$1 remote_url=$2 listing remote_main status=0 local_roots remote_roots root

  git_integrity_is_zero_sha "$local_sha" && return 0
  if [[ -z "$remote_url" ]]; then
    printf '%s\n' "pre-push: Git passed no remote URL; cannot compare history with the remote's main" >&2
    return 1
  fi
  # Only stdout is parsed; transport warnings on stderr reach the terminal.
  listing=$(git ls-remote --exit-code "$remote_url" refs/heads/main </dev/null) || status=$?
  if [[ "$status" -eq 2 ]]; then
    printf 'pre-push: %s has no main branch; refusing to push history that cannot be compared with it\n' "$remote_url" >&2
    return 1
  fi
  if [[ "$status" -ne 0 ]]; then
    printf 'pre-push: could not read main from %s\n' "$remote_url" >&2
    return 1
  fi
  remote_main=${listing%%$'\t'*}
  if [[ "${listing#*$'\t'}" != refs/heads/main ]] || ! [[ "$remote_main" =~ ^[0-9a-f]{40}$|^[0-9a-f]{64}$ ]]; then
    printf 'pre-push: unexpected main listing from %s: %s\n' "$remote_url" "$listing" >&2
    return 1
  fi

  if ! git cat-file -e "$remote_main^{commit}" 2>/dev/null; then
    if ! git fetch --quiet --no-tags --no-write-fetch-head "$remote_url" refs/heads/main </dev/null; then
      printf 'pre-push: could not fetch main from %s\n' "$remote_url" >&2
      return 1
    fi
    if ! git cat-file -e "$remote_main^{commit}" 2>/dev/null; then
      printf 'pre-push: main on %s moved during the check; retry the push\n' "$remote_url" >&2
      return 1
    fi
  fi

  # Shared ancestry is not enough: a merge can join replaced history onto the
  # new main. Every root of the pushed history must be a root of main.
  if ! local_roots=$(git rev-list --max-parents=0 "$local_sha" </dev/null) ||
    ! remote_roots=$(git rev-list --max-parents=0 "$remote_main" </dev/null); then
    printf 'pre-push: could not compare %s with main on %s\n' "$local_sha" "$remote_url" >&2
    return 1
  fi
  while IFS= read -r root; do
    [[ -n "$root" ]] || continue
    if [[ $'\n'"$remote_roots"$'\n' != *$'\n'"$root"$'\n'* ]]; then
      printf "pre-push: %s reaches root commit %s, which main on %s does not; this checkout holds a replaced history, see 'just adopt-new-history' in docs/local-shipping-gate.md\n" "$local_sha" "$root" "$remote_url" >&2
      return 1
    fi
  done <<<"$local_roots"
}

git_integrity_check_local_ci_attestation() {
  local expected_sha=$1 git_dir marker attested line_count
  if ! git_dir=$(git rev-parse --absolute-git-dir 2>/dev/null); then
    printf '%s\n' "local-ci: could not resolve the attestation path" >&2
    return 1
  fi
  marker="$git_dir/local-ci-attestation"
  if [[ ! -f "$marker" || -L "$marker" ]]; then
    printf "local-ci: no trusted attestation for %s; run 'just ci-attest'\n" "$expected_sha" >&2
    return 1
  fi
  if ! line_count=$(wc -l <"$marker" 2>/dev/null) || ! attested=$(sed -n '1p' "$marker" 2>/dev/null); then
    printf 'local-ci: could not read attestation at %s\n' "$marker" >&2
    return 1
  fi
  if [[ "$line_count" -ne 1 ]] || ! [[ "$attested" =~ ^[0-9a-f]{40}$|^[0-9a-f]{64}$ ]]; then
    printf "local-ci: malformed attestation at %s; remove it and run 'just ci-attest'\n" "$marker" >&2
    return 1
  fi
  if [[ "$attested" != "$expected_sha" ]]; then
    printf "local-ci: attestation covers %s, not %s; run 'just ci-attest'\n" "${attested:0:12}" "${expected_sha:0:12}" >&2
    return 1
  fi
}
