#!/bin/sh

# If a command fails then the deploy stops
set -eu

cd "$(CDPATH= cd "$(dirname "$0")" && pwd)"

command -v hugo >/dev/null 2>&1 || { printf "Hugo is not installed.\n" >&2; exit 1; }
if [ ! -e public/.git ]; then
  printf "The public submodule is not initialized. Run git submodule update --init public first.\n" >&2
  exit 1
fi
if [ "$(git symbolic-ref --quiet --short HEAD || true)" != main ]; then
  printf "Deploy from the source repository's main branch.\n" >&2
  exit 1
fi

printf "\033[0;32mDeploying updates to GitHub...\033[0m\n"

# Commit message.
msg="rebuilding site $(date)"
if [ -n "$*" ]; then
  msg="$*"
fi

# Fetch first, but do not merge over locally generated files.
git -C public fetch origin main
if ! git -C public merge-base --is-ancestor main origin/main &&
   ! git -C public merge-base --is-ancestor origin/main main; then
  printf "The public main branch has diverged from origin/main. Resolve its commits before deploying.\n" >&2
  exit 1
fi

# Verify push authentication for both repositories before building or committing.
# --dry-run checks the push without publishing any changes.
printf "Checking push access for both repositories...\n"
git push --dry-run origin main
# Checking the fetched tip avoids a false non-fast-forward failure when local main is behind.
git -C public push --dry-run origin refs/remotes/origin/main:refs/heads/main

# public is generated output. Keep a recoverable copy before switching or fast-forwarding;
# applying it afterwards would recreate conflicts with files now tracked by the remote.
if [ "$(git -C public symbolic-ref --quiet --short HEAD || true)" != main ] ||
   ! git -C public merge-base --is-ancestor origin/main HEAD; then
  if [ -n "$(git -C public status --porcelain --untracked-files=normal)" ]; then
    git -C public stash push --include-untracked -m "deploy.sh backup before sync $(date)"
    public_backup=$(git -C public rev-parse refs/stash)
    printf "Saved public changes (including untracked files) in stash %s.\n" "$public_backup"
    printf "This backup will be retained; Hugo will rebuild public from the source files.\n"
  fi
fi

# Preserve fast-forward-only history, including local commits from a failed earlier push.
git -C public switch main
git -C public merge --ff-only origin/main

# Build the project.
hugo # if using a theme, replace with `hugo -t <YOURTHEME>`

# Go To Public folder
cd public

# Add changes to git.
git add -A

# Commit changes.
if ! git diff --cached --quiet; then
  git commit -m "$msg"
else
  printf "\033[0;33mNo generated site changes to commit.\033[0m\n"
fi
git push origin main

# back to the scr folder
cd ..
 
# add changes to git
git add -A

# Commit changes
if ! git diff --cached --quiet; then
  git commit -m "$msg"
else
  printf "\033[0;33mNo source changes to commit.\033[0m\n"
fi
git push origin main
