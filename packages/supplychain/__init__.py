"""Supply-chain controls (C-20, C-27). Owner: Rinal.

- ``models``: the model checksum loader. Pinned revision, SHA-256 of every file, safetensors
  only (T-20, T-25).
- ``pins``: fails on CI actions or container images referenced by a moving tag (T-24).
- ``admission``: the admission rule for new dependencies (C-27, T-23).
- ``aibom``: the AI bill of materials (models, datasets, MCP server) in CycloneDX.
"""
