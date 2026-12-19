# Third-party notices

TraceMesh depends on third-party software. No project license has been selected in this release preparation. Confirm the repository's licensing terms with its owner before distributing it.

The production frontend build generates `third-party-notices.txt` in the served static directory from the installed production npm packages. The Python package inventory is in [third-party-python.json](third-party-python.json), with exact versions and hashes in [the runtime lockfile](backend/requirements.lock). Python wheels retain their own distribution metadata and license files in the backend image.

The container base images and their operating-system packages have separate license obligations. Preserve their supplied license and attribution files. Review any package marked “see distribution metadata” and verify applicable notice and source-availability obligations for the final images before publication. This inventory is an aid to review and does not establish project licensing or legal approval.
