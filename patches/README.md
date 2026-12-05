# Upstream compatibility patches

Store minimal Git-format patches here, list them in `series`, and run the pinned source validation job after every upstream update. The configurable large-file API rate patch preserves upstream behavior by default and is applied against the exact pinned upstream source. Do not patch version manifests or add local secrets.
