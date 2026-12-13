#!/usr/bin/env bash
set -eu
date=$(/bin/date '+%Y%m%d')
mkdir -p cache
touch cache/dateOfLastRun
if [[ "$(cat cache/dateOfLastRun)" != "$date" ]]; then
    rm -f cache/nextbike.xml
fi
rm -rf cache/overpass
# FORGEJO_DEPLOY_KEY: base64 encoded private SSH deploy key with write access to this repo
key_file=$(mktemp)
echo "$FORGEJO_DEPLOY_KEY" | base64 -d >"$key_file"
chmod 600 "$key_file"
export GIT_SSH_COMMAND="ssh -i $key_file -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new"
git clone "ssh://git@$FORGEJO_HOST/starsep/NextbikeOSM.git" --depth 1 --branch generated output
uv run --no-dev --no-progress python main.py
(
    cd output || exit 1
    git config user.name "NextbikeOSMBot"
    git config user.email "<>"
    git add .
    git commit -m "Update $date"
    # pushing to generated triggers .forgejo/workflows/deploy.yml (sync to Bunny S3)
    git push origin generated
)
echo "$date" > cache/dateOfLastRun
