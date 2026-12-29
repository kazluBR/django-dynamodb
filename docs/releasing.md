# Releasing

Releases publish to PyPI from a version tag, never from a
branch push.

1. Bump the version in pyproject.toml and update
   CHANGELOG.md in a pull request.
2. Merge to master.
3. Create an annotated tag with the v prefix on the merge
   commit, for example v0.1.0. Tag and pyproject version
   must match; a tag is never moved.
4. The publish workflow verifies the tag against
   pyproject.toml, builds sdist and wheel, runs twine
   check, and uploads through PyPI trusted publishing.
   No API token is stored in the repository. The publish
   environment requires maintainer approval.
5. Create the GitHub Release from the tag with the
   changelog entry.
