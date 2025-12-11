#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
MCP Client 单工具测试示例

每个工具单独测试，便于调试和排查问题
支持通过参数或 HTTP Header X-User-Id 传递用户ID
"""

import asyncio
import json
import sys
import httpx
from contextlib import asynccontextmanager
from mcp import ClientSession
from mcp.client.sse import sse_client


# ==================== 测试用户ID ====================
# 从数据库中获取的真实用户ID（有订单数据的用户）
TEST_USER_IDS = [
    "0fe1676cfd0c4f8ca31387d007a010b4",  # 12个订单，状态：1,3,5,6
    "799f8b6f960f4b38bcb64a3b8dff75b1",  # 10个订单，状态：1,2,3,4,5
    "1b97d63283ae4075bc88e8fb831f691f",  # 9个订单，状态：1,2,3,5,6
]


# ==================== 辅助函数 ====================
async def check_server(url: str) -> bool:
    """检查服务器是否可访问"""
    try:
        base_url = url.replace('/mcp/sse', '')
        status_url = f"{base_url}/mcp/status"
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.get(status_url)
            return response.status_code == 200
    except Exception:
        return False


def print_error(message: str):
    """打印错误信息"""
    print(f"\n❌ 错误: {message}")


def print_warning(message: str):
    """打印警告信息"""
    print(f"\n⚠️  警告: {message}")


def print_success(message: str):
    """打印成功信息"""
    print(f"\n✓ {message}")


# ==================== 工具测试函数 ====================
async def test_product_search():
    """测试工具1: 商品搜索"""
    print("\n" + "="*60)
    print("测试工具1: product_search (商品搜索)")
    print("="*60)
    
    sse_url = "http://175.178.163.41:8085/mcp/sse"
    
    if not await check_server(sse_url):
        print_error("无法连接到 MCP Server")
        return
    
    try:
        async with sse_client(sse_url) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                print_success("已连接到 MCP Server")
                
                # 获取工具列表
                tools = await session.list_tools()
                print(f"可用工具: {[t.name for t in tools.tools]}")
                
                # 测试商品搜索
                keyword = "Apple"  # 使用更可能匹配的关键词
                print(f"\n正在搜索商品: '{keyword}'...")
                result = await session.call_tool(
                    "product_search",
                    arguments={
                        "keyword": keyword,
                        "page": 1,
                        "pageSize": 5
                    }
                )
                
                # 处理结果
                for content in result.content:
                    if content.type == "text":
                        data = json.loads(content.text)
                        print(f"\n搜索结果:")
                        print(f"  关键词: {data.get('keyword')}")
                        print(f"  总计: {data.get('total', 0)} 个商品")
                        print(f"  当前页: {data.get('page', 1)}")
                        print(f"  每页数量: {data.get('pageSize', 10)}")
                        
                        # 注意：返回的字段是 'records' 而不是 'products'
                        records = data.get('records', [])
                        print(f"  商品列表 (共 {len(records)} 条):")
                        for i, prod in enumerate(records[:5], 1):
                            print(f"    {i}. {prod.get('prodName', 'N/A')}: ¥{prod.get('price', 0)}")
                        
                        if len(records) == 0:
                            print_warning("搜索结果为空")
                            print("  提示: 可以尝试其他关键词，如: iPhone, 手机, 笔记本 等")
                        break
                
                # 处理结果
                for content in result.content:
                    if content.type == "text":
                        data = json.loads(content.text)
                        print(f"\n搜索结果:")
                        print(f"  关键词: {data.get('keyword')}")
                        print(f"  总计: {data.get('total', 0)} 个商品")
                        print(f"  当前页: {data.get('page', 1)}")
                        print(f"  每页数量: {data.get('pageSize', 10)}")
                        
                        # 注意：返回的字段是 'records' 而不是 'products'
                        records = data.get('records', [])
                        print(f"  商品列表 (共 {len(records)} 条):")
                        for i, prod in enumerate(records[:5], 1):
                            print(f"    {i}. {prod.get('prodName', 'N/A')}: ¥{prod.get('price', 0)}")
                        
                        if len(records) == 0:
                            print_warning("搜索结果为空，可能原因：")
                            print("  1. 数据库中没有匹配的商品")
                            print("  2. 商品状态不是上架状态")
                            print("  3. 搜索关键词不匹配")
    
    except Exception as e:
        print_error(f"测试失败: {e}")
        import traceback
        traceback.print_exc()


async def test_category_list():
    """测试工具2: 分类列表"""
    print("\n" + "="*60)
    print("测试工具2: category_list (分类列表)")
    print("="*60)
    
    sse_url = "http://175.178.163.41:8085/mcp/sse"
    
    if not await check_server(sse_url):
        print_error("无法连接到 MCP Server")
        return
    
    try:
        async with sse_client(sse_url) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                print_success("已连接到 MCP Server")
                
                # 测试获取分类列表
                print("\n正在获取顶级分类列表...")
                result = await session.call_tool("category_list", arguments={})
                
                for content in result.content:
                    if content.type == "text":
                        data = json.loads(content.text)
                        categories = data.get('categories', [])
                        print(f"\n分类结果:")
                        print(f"  父分类ID: {data.get('parentId', 0)}")
                        print(f"  分类数量: {data.get('count', 0)}")
                        print(f"  分类列表:")
                        for i, cat in enumerate(categories[:10], 1):
                            print(f"    {i}. {cat.get('categoryName', 'N/A')} (ID: {cat.get('categoryId')})")
                        
                        if len(categories) == 0:
                            print_warning("分类列表为空")
    
    except Exception as e:
        print_error(f"测试失败: {e}")
        import traceback
        traceback.print_exc()


async def test_cart_view(user_id: str = None):
    """测试工具3: 查看购物车"""
    print("\n" + "="*60)
    print("测试工具3: cart_view (查看购物车)")
    print("="*60)
    
    sse_url = "http://175.178.163.41:8085/mcp/sse"
    
    if not await check_server(sse_url):
        print_error("无法连接到 MCP Server")
        return
    
    # 使用提供的用户ID或第一个测试用户ID
    test_user_id = user_id or TEST_USER_IDS[0]
    
    print(f"\n使用用户ID: {test_user_id}")
    print("提示: 用户ID可通过参数或 HTTP Header X-User-Id 传递")
    
    try:
        async with sse_client(sse_url) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                print_success("已连接到 MCP Server")
                
                # 测试查看购物车（通过参数传递用户ID）
                print(f"\n正在查询用户购物车...")
                result = await session.call_tool(
                    "cart_view",
                    arguments={"userId": test_user_id}
                )
                
                for content in result.content:
                    if content.type == "text":
                        data = json.loads(content.text)
                        print(f"\n购物车结果:")
                        print(f"  用户ID: {data.get('userId')}")
                        print(f"  是否找到: {data.get('found', False)}")
                        print(f"  购物项数量: {data.get('count', 0)}")
                        print(f"  商品总数量: {data.get('totalCount', 0)}")
                        print(f"  总金额: ¥{data.get('totalAmount', 0)}")
                        
                        items = data.get('items', [])
                        if items:
                            print(f"\n  购物车商品列表 (前5项):")
                            for i, item in enumerate(items[:5], 1):
                                print(f"    {i}. {item.get('prodName', 'N/A')}")
                                print(f"       数量: {item.get('prodCount', 0)}")
                                print(f"       价格: ¥{item.get('price', 0)}")
                                print(f"       小计: ¥{item.get('actualTotal', item.get('productTotalAmount', 0))}")
                        else:
                            print_warning("购物车为空")
    
    except Exception as e:
        print_error(f"测试失败: {e}")
        import traceback
        traceback.print_exc()


async def test_order_query(user_id: str = None, status: int = 0):
    """测试工具4: 订单查询（按用户ID和状态）"""
    print("\n" + "="*60)
    print("测试工具4: order_query (订单查询)")
    print("="*60)
    
    sse_url = "http://175.178.163.41:8085/mcp/sse"
    
    if not await check_server(sse_url):
        print_error("无法连接到 MCP Server")
        return
    
    # 使用提供的用户ID或第一个测试用户ID
    test_user_id = user_id or TEST_USER_IDS[0]
    
    # 订单状态：0-全部，1-待付款，2-待发货，3-待收货，4-待评价，5-交易成功，6-交易失败
    status_texts = {
        0: "全部",
        1: "待付款",
        2: "待发货",
        3: "待收货",
        4: "待评价",
        5: "交易成功",
        6: "交易失败"
    }
    
    print(f"\n使用用户ID: {test_user_id}")
    print(f"订单状态: {status} ({status_texts.get(status, '未知')})")
    print("提示: 用户ID可通过参数或 HTTP Header X-User-Id 传递")
    
    try:
        async with sse_client(sse_url) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                print_success("已连接到 MCP Server")
                
                # 测试查询订单（通过参数传递用户ID）
                print(f"\n正在查询订单...")
                result = await session.call_tool(
                    "order_query",
                    arguments={
                        "userId": test_user_id,
                        "status": status,
                        "page": 1,
                        "pageSize": 10
                    }
                )
                
                for content in result.content:
                    if content.type == "text":
                        data = json.loads(content.text)
                        print(f"\n订单查询结果:")
                        print(f"  用户ID: {data.get('userId')}")
                        print(f"  订单状态: {data.get('status')} ({data.get('statusText', '未知')})")
                        print(f"  页码: {data.get('page', 1)}")
                        print(f"  每页数量: {data.get('pageSize', 10)}")
                        print(f"  总订单数: {data.get('total', 0)}")
                        print(f"  当前页订单数: {data.get('count', 0)}")
                        
                        orders = data.get('orders', [])
                        if orders:
                            print(f"\n  订单列表 (前5个):")
                            for i, order in enumerate(orders[:5], 1):
                                print(f"    {i}. 订单号: {order.get('orderNumber')}")
                                print(f"       状态: {order.get('status')} ({order.get('statusText', '未知')})")
                                print(f"       实付金额: ¥{order.get('actualTotal', 0)}")
                                items = order.get('items', [])
                                if items:
                                    print(f"       商品项数: {len(items)}")
                                    for j, item in enumerate(items[:2], 1):
                                        print(f"         {j}. {item.get('prodName', 'N/A')} x{item.get('prodCount', 0)}")
                        else:
                            print_warning("未找到订单")
                            print(f"  可能原因:")
                            print(f"    1. 用户ID不正确")
                            print(f"    2. 该用户没有指定状态的订单")
                            print(f"    3. 订单已被删除")
    
    except Exception as e:
        print_error(f"测试失败: {e}")
        import traceback
        traceback.print_exc()


# ==================== 主函数 ====================
async def main():
    """运行所有工具测试"""
    print("="*60)
    print("Mall4j MCP Client 单工具测试")
    print("="*60)
    
    sse_url = "http://175.178.163.41:8085/mcp/sse"
    print(f"\n正在检查 MCP Server: {sse_url}")
    
    if not await check_server(sse_url):
        print_error("无法连接到 MCP Server！")
        print("\n请先启动 MCP Server:")
        print("  docker restart mall4j-admin")
        print("\n然后再次运行此脚本:")
        print("  python3 mcp_client_example.py")
        sys.exit(1)
    
    print_success("MCP Server 运行正常")
    
    try:
        # 依次测试每个工具
        await test_product_search()
        await test_category_list()
        
        # 测试购物车（使用3个不同用户）
        print("\n" + "="*60)
        print("测试购物车 - 使用3个不同用户")
        print("="*60)
        for i, user_id in enumerate(TEST_USER_IDS, 1):
            print(f"\n--- 用户 {i}/{len(TEST_USER_IDS)} ---")
            await test_cart_view(user_id)
        
        # 测试订单查询（使用3个不同用户，测试不同状态）
        print("\n" + "="*60)
        print("测试订单查询 - 使用3个不同用户，测试不同状态")
        print("="*60)
        for i, user_id in enumerate(TEST_USER_IDS, 1):
            print(f"\n--- 用户 {i}/{len(TEST_USER_IDS)} - 全部订单 ---")
            await test_order_query(user_id, status=0)
            
            # 测试特定状态（待付款）
            print(f"\n--- 用户 {i}/{len(TEST_USER_IDS)} - 待付款订单 ---")
            await test_order_query(user_id, status=1)
        
        print("\n" + "="*60)
        print("✓ 所有工具测试完成")
        print("="*60)
        
    except KeyboardInterrupt:
        print("\n\n⚠️  测试被中断")
        sys.exit(130)
    except Exception as e:
        print_error(f"运行出错: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    # 配置 UTF-8 输出
    if sys.version_info >= (3, 7):
        try:
            sys.stdout.reconfigure(encoding='utf-8')
        except Exception:
            pass
    
    # 运行测试
    asyncio.run(main())
