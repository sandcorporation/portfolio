"""The `initialize` instructions every MCP client reads first (sandcorp-kit `MCP.INSTRUCTIONS`)."""

INSTRUCTIONS = (
    "Sandcorp portfolio site (https://sandcorp.co.kr). Portfolio items, proposals and blog posts "
    "(/blog) are block documents; call block_schema to see the block types before writing one. "
    "Before writing or rewriting a proposal, read proposal_guide first: it gives the writing "
    "rules and the recommended block order (외주 플랫폼 submissions: platform_mode + "
    "export_proposal_pdf). Before writing or rewriting a blog post, read "
    "blog_guide first. Development tips (/tips) are one markdown body each; before writing or "
    "rewriting a tip, read tip_guide first. YouTube Shorts on the home page come in from the "
    "channel by themselves (every 30 minutes, newest in front); only hiding (is_visible), order "
    "(position, smaller first) and link need changing, with list_shorts/update_short. add_short "
    "is only for putting one up before the automatic sync or bringing back a deleted one. The "
    "outsourced-work services (home 「외주로 맡는 일」 cards and /services/<slug> pages) are rows "
    "of fixed sections; before writing or rewriting one, read service_guide first."
)
