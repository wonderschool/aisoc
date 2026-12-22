# Wonderschool deployment source

This fork maintains the API changes required by the Wonderschool deployment.
Deployment manifests, access rosters and secret references remain in
`wonderschool/argocd-apps`; credentials are never stored in this source tree.

`services/api/Dockerfile.wonderschool` layers the reviewed SSO provisioning
module and the operator SSO configuration CLI over the immutable upstream v24.5.0 API image. The upstream image remains
the dependency, migration and runtime baseline. Updating that baseline is an
explicit change: keep the lockfile, source module and runtime tests compatible.

The maintained API publisher depends on every inherited SSO (live) job,
which tests against an isolated Postgres database and local identity providers.
Only a `push` to this fork's `main` branch may publish
`ghcr.io/wonderschool/aisoc-core-api`, with `main` and `sha-<commit>` tags.
Pull requests and manual workflow dispatches cannot run the publishing job.
The runtime image contains no additional test dependencies.

The inherited SSO checks remain in place. Use the SSO (live) workflow for this
maintained image; upstream publishing workflows target the upstream registry.
Google client credentials, callback registration, and browser sign-in are
operator configuration; passing the local OIDC tests does not establish that
Google sign-in works against the production client.
