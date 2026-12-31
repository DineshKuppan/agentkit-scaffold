from llama_index.core import Document
from llama_index.core.node_parser import MarkdownNodeParser, SentenceSplitter


def chunk(text: str, source: str, strategy: str = "auto") -> list[str]:
    """auto: markdown by headings then by size, code by syntax, the rest by sentence."""
    if strategy == "auto":
        if source.endswith(".md"):
            strategy = "markdown"
        elif source.endswith(".py"):
            strategy = "code"
        else:
            strategy = "sentence"

    docs = [Document(text=text)]
    sized = SentenceSplitter(chunk_size=512, chunk_overlap=64)
    if strategy == "markdown":
        nodes = sized(MarkdownNodeParser().get_nodes_from_documents(docs))
    elif strategy == "code":
        # Needs: uv add tree-sitter tree-sitter-language-pack
        from llama_index.core.node_parser import CodeSplitter

        nodes = CodeSplitter(language="python").get_nodes_from_documents(docs)
    else:
        nodes = sized.get_nodes_from_documents(docs)
    return [n.get_content() for n in nodes if n.get_content().strip()]
