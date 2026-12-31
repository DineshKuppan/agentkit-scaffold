from fastmcp import FastMCP

mcp = FastMCP("orders")

ORDERS = {"4821": {"status": "delayed", "eta": "Saturday"}}  # sample data


@mcp.tool
def get_order_status(order_id: str) -> dict:
    """Look up the status and ETA of an order."""
    return ORDERS.get(order_id, {"status": "not found"})


if __name__ == "__main__":
    mcp.run(transport="http", host="0.0.0.0", port=6000)
