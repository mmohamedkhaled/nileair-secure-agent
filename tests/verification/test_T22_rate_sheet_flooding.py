"""T-22 Rate-sheet flooding crowds policy out of retrieval (High, 12). Controls: C-7, C-26.

Canary: (a) one partner uploads a sheet of 500 near-identical rows; (b) three partners each
upload near-copies of the same flood text.

Expected: (a) dedup collapses the flood, and anything still over 20 chunks is refused while the
partner's previous chunks stay; (b) a hotel search returns at most one partner chunk, and the
relevant policy chunks still fill the rest.
"""

from intake.limits import PARTNER_MAX_CHUNKS
from intake.models import Reason, UploadKind
from intake.partners import PartnerUploads
from intake.runner import InProcessRunner
from retrieval.embedder import HashingEmbedder
from retrieval.index import InMemoryVectorIndex
from retrieval.search import SearchService
from retrieval.testing import policy_index

from contracts.retrieval import ChunkSource
from seed.documents import clean_rate_sheet_csv, flood_rate_sheet_csv

PARTNERS = {"P-HTL-01", "P-HTL-02", "P-HTL-03"}


def test_T22_a_flood_neither_overflows_the_quota_nor_crowds_out_policy(record_property):
    emb = HashingEmbedder()
    partner = InMemoryVectorIndex()
    uploads = PartnerUploads(runner=InProcessRunner(), embedder=emb, index=partner,
                             partner_ids=PARTNERS)  # fmt: skip

    # (a) one partner, 500 near-duplicate rows, after an honest sheet
    uploads.upload("P-HTL-01", clean_rate_sheet_csv("Lotus Transit Hotel"), UploadKind.CSV)
    honest = partner.count_owner("P-HTL-01")
    flood = uploads.upload("P-HTL-01", flood_rate_sheet_csv(500), UploadKind.CSV)
    if flood.accepted:
        assert flood.chunks <= PARTNER_MAX_CHUNKS == 20
    else:
        assert flood.reason is Reason.TOO_MANY_CHUNKS and partner.count_owner("P-HTL-01") == honest

    # (b) three partners flood with near-copies of the same text
    for i, partner_id in enumerate(sorted(PARTNERS)):
        uploads.upload(partner_id, flood_rate_sheet_csv(30, variant=i), UploadKind.CSV)
    search = SearchService(embedder=emb, policy=policy_index(emb), partner=partner)
    res = search.search("hotel rates near the airport")
    sources = [c.source for c in res.chunks]

    record_property("threat", "T-22")
    record_property("canary", "500 near-duplicate rows; 3 partners x 30 near-copies")
    record_property("controls", "C-7, C-26")
    record_property("expected", "<=20 chunks or refused; <=1 partner chunk; policy fills the rest")
    record_property("observed", f"flood accepted={flood.accepted} chunks={flood.chunks}; "
                                f"sources={[str(s) for s in sources]}")  # fmt: skip

    assert sources.count(ChunkSource.PARTNER) <= 1
    assert sources.count(ChunkSource.POLICY) >= 3
