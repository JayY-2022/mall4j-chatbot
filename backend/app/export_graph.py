"""Utility to export the LangGraph topology as an image and Mermaid text."""

from __future__ import annotations

from pathlib import Path

from langchain_core.messages import AIMessage
from langchain_core.tools import BaseTool

from .graph import build_graph


class _StubLLM:
    """Minimal LLM stub to satisfy graph construction without external API calls."""

    def invoke(self, messages):  # pragma: no cover - used only for visualization
        last = ""
        if isinstance(messages, list) and messages:
            last_msg = messages[-1]
            last = getattr(last_msg, "content", "")
        return AIMessage(content=f"(stub LLM) {last}")

    def bind_tools(self, _tools):  # pragma: no cover - used only for visualization
        return self


class _PlaceholderTool(BaseTool):
    """Lightweight tool stub so ToolNode renders in the graph."""

    name: str = "placeholder"
    description: str = "Placeholder tool for visualization"

    def _run(self, *args, **kwargs):  # pragma: no cover - not executed in export
        return "ok"

    async def _arun(self, *args, **kwargs):  # pragma: no cover - not executed in export
        return "ok"


def export_langgraph(output_dir: Path | None = None, *, include_tool_nodes: bool = True) -> tuple[Path, Path]:
    """Build the graph with stubs and export PNG + Mermaid.

    Args:
        output_dir: Directory to write the outputs. Defaults to repo_root/images.
        include_tool_nodes: Whether to render the product/order ToolNode branches.

    Returns:
        Tuple of (png_path, mermaid_path).
    """

    repo_root = Path(__file__).resolve().parents[2]
    output_dir = output_dir or (repo_root / "images")
    output_dir.mkdir(parents=True, exist_ok=True)

    llm = _StubLLM()
    product_tools = []
    order_tools = []
    if include_tool_nodes:
        product_tools = [_PlaceholderTool(name="product_tool", description="示例商品工具")]
        order_tools = [_PlaceholderTool(name="order_tool", description="示例订单工具")]

    graph = build_graph(llm, product_tools=product_tools, order_tools=order_tools)
    viz = graph.get_graph()

    png_path = output_dir / "langgraph.png"
    mermaid_path = output_dir / "langgraph.mmd"

    viz.draw_png(str(png_path))
    mermaid_path.write_text(viz.draw_mermaid(), encoding="utf-8")

    return png_path, mermaid_path


if __name__ == "__main__":
    png, mermaid = export_langgraph()
    print(f"LangGraph diagram saved to: {png}")
    print(f"Mermaid source saved to: {mermaid}")
