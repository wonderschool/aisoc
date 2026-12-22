# Wonderschool deployment source

This fork maintains the API changes required by the Wonderschool deployment.
Deployment manifests, access rosters and secret references remain in
`wonderschool/argocd-apps`; credentials are never stored in this source tree.

`services/api/Dockerfile.wonderschool` layers the reviewed SSO provisioning
module and the operator SSO configuration CLI over the immutable upstream v24.5.0 API image. The upstream image remains
the dependency, migration and runtime baseline. Updating that baseline is an
explicit change: keep the lockfile, source module and runtime tests compatible.

The Wonderschool API workflow tests the actual image against an isolated
Postgres database and a local OIDC provider, then publishes
`ghcr.io/wonderschool/aisoc-core-api`. Same-repository PRs receive a
`sha-<source-commit>` candidate image. Only builds from `main` update the
`main` tag used by deployment automation. External PRs cannot publish images.
The production runtime target excludes test dependencies.

Only the Wonderschool workflow should be enabled in this fork. Upstream
publishing workflows target the upstream registry and are retained disabled.
Google client credentials, callback registration, and browser sign-in are
operator configuration; passing the local OIDC tests does not establish that
Google sign-in works against the production client.
