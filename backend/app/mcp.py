"""Mock MCP tool implementations for local testing."""
from typing import Any, Dict


def get_order_status(order_id: str, user_id: str) -> Dict[str, Any]:
    return {
        "order_id": order_id,
        "user_id": user_id,
        "status": "shipped",
        "items": [
            {"sku": "SKU-123", "name": "示例商品", "qty": 1, "total": 199.0},
        ],
        "total": 199.0,
        "last_update": "2024-01-01T10:00:00Z",
    }


def get_order_history(user_id: str) -> Dict[str, Any]:
    return {
        "user_id": user_id,
        "orders": [
            {"order_id": "ORD-1", "status": "delivered", "total": 99.0},
            {"order_id": "ORD-2", "status": "shipped", "total": 199.0},
        ],
    }


def get_product_details(product_id: str) -> Dict[str, Any]:
    return {
        "product_id": product_id,
        "name": "示例商品",
        "price": 199.0,
        "availability": "in_stock",
        "description": "用于本地测试的商品占位数据",
    }


def search_products(query: str) -> Dict[str, Any]:
    return {
        "query": query,
        "results": [
            {"product_id": "SKU-123", "name": "示例商品", "price": 199.0},
            {"product_id": "SKU-456", "name": "测试商品", "price": 299.0},
        ],
    }
