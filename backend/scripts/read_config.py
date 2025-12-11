#!/usr/bin/env python3
"""
从数据库读取 mall-chatbot 的配置信息（langfuse、mem0、llm）
"""
import json
import sqlite3
import sys
from pathlib import Path

# 默认数据库路径
_BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = str(_BASE_DIR / "backend_data" / "config.db")


def read_config_from_db(db_path: str = DEFAULT_DB_PATH) -> dict:
    """从数据库读取配置信息"""
    try:
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        
        # 查询配置数据
        cursor.execute("SELECT data FROM runtime_config WHERE id = 1")
        row = cursor.fetchone()
        
        conn.close()
        
        if row is None:
            print("警告: 数据库中没有配置数据")
            return {
                "llm": {
                    "default_llm_model": "未设置",
                    "llm_api_base": "未设置",
                    "llm_api_key": "未设置",
                },
                "langfuse": {
                    "langfuse_host": "未设置",
                    "langfuse_public_key": "未设置",
                    "langfuse_secret_key": "未设置",
                },
                "mem0": {
                    "mem0_url": "未设置",
                    "mem0_token": "未设置",
                    "mem0_custom_instructions": "未设置",
                }
            }
        
        # 解析 JSON 数据
        config_data = json.loads(row["data"])
        
        # 提取需要的配置信息
        result = {
            "llm": {
                "default_llm_model": config_data.get("default_llm_model", "未设置"),
                "llm_api_base": config_data.get("llm_api_base") or "未设置",
                "llm_api_key": config_data.get("llm_api_key") or "未设置",
            },
            "langfuse": {
                "langfuse_host": config_data.get("langfuse_host") or "未设置",
                "langfuse_public_key": config_data.get("langfuse_public_key") or "未设置",
                "langfuse_secret_key": config_data.get("langfuse_secret_key") or "未设置",
            },
            "mem0": {
                "mem0_url": config_data.get("mem0_url") or "未设置",
                "mem0_token": config_data.get("mem0_token") or "未设置",
                "mem0_custom_instructions": config_data.get("mem0_custom_instructions", "")[:100] + "..." if config_data.get("mem0_custom_instructions") and len(config_data.get("mem0_custom_instructions", "")) > 100 else (config_data.get("mem0_custom_instructions") or "未设置"),
            }
        }
        
        return result
        
    except sqlite3.Error as e:
        print(f"数据库错误: {e}")
        sys.exit(1)
    except Exception as e:
        print(f"读取配置时出错: {e}")
        sys.exit(1)


def print_config(config: dict):
    """格式化打印配置信息"""
    print("=" * 60)
    print("mall-chatbot 配置信息")
    print("=" * 60)
    
    print("\n【LLM 配置】")
    print(f"  默认模型: {config['llm']['default_llm_model']}")
    print(f"  API 地址: {config['llm']['llm_api_base']}")
    print(f"  API 密钥: {config['llm']['llm_api_key']}")
    
    print("\n【Langfuse 配置】")
    print(f"  主机地址: {config['langfuse']['langfuse_host']}")
    print(f"  公钥: {config['langfuse']['langfuse_public_key']}")
    print(f"  密钥: {config['langfuse']['langfuse_secret_key']}")
    
    print("\n【Mem0 配置】")
    print(f"  URL: {config['mem0']['mem0_url']}")
    print(f"  Token: {config['mem0']['mem0_token']}")
    print(f"  自定义指令: {config['mem0']['mem0_custom_instructions']}")
    
    print("\n" + "=" * 60)


def main():
    """主函数"""
    import argparse
    
    parser = argparse.ArgumentParser(description="读取 mall-chatbot 配置信息")
    parser.add_argument(
        "--db-path",
        type=str,
        default=DEFAULT_DB_PATH,
        help=f"数据库路径 (默认: {DEFAULT_DB_PATH})"
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="以 JSON 格式输出"
    )
    
    args = parser.parse_args()
    
    # 读取配置
    config = read_config_from_db(args.db_path)
    
    # 输出配置
    if args.json:
        print(json.dumps(config, ensure_ascii=False, indent=2))
    else:
        print_config(config)


if __name__ == "__main__":
    main()

