#!/usr/bin/env python3
"""
从 mall4j 数据库查询所有用户的登录用户名和密码
"""
import pymysql
import json
import sys
from typing import List, Dict

# 数据库配置
DB_CONFIG = {
    "host": "mall4j-mysql",  # Docker 网络中的服务名
    "port": 3306,
    "user": "root",
    "password": "root",
    "database": "yami_shops",
    "charset": "utf8mb4",
}


def query_sys_users() -> List[Dict]:
    """查询系统管理员用户 (tz_sys_user)"""
    conn = None
    try:
        conn = pymysql.connect(**DB_CONFIG)
        cursor = conn.cursor(pymysql.cursors.DictCursor)
        
        sql = """
            SELECT 
                user_id,
                username,
                password,
                email,
                mobile,
                status,
                create_time
            FROM tz_sys_user
            ORDER BY user_id
        """
        cursor.execute(sql)
        results = cursor.fetchall()
        
        users = []
        for row in results:
            users.append({
                "type": "系统管理员",
                "user_id": row["user_id"],
                "username": row["username"],
                "password": row["password"],
                "email": row["email"],
                "mobile": row["mobile"],
                "status": "正常" if row["status"] == 1 else "禁用",
                "create_time": str(row["create_time"]) if row["create_time"] else None,
            })
        
        return users
    except Exception as e:
        print(f"查询系统用户时出错: {e}", file=sys.stderr)
        return []
    finally:
        if conn:
            conn.close()


def query_normal_users() -> List[Dict]:
    """查询普通用户 (tz_user)"""
    conn = None
    try:
        conn = pymysql.connect(**DB_CONFIG)
        cursor = conn.cursor(pymysql.cursors.DictCursor)
        
        sql = """
            SELECT 
                user_id,
                nick_name,
                login_password,
                user_mail,
                user_mobile,
                status,
                user_regtime
            FROM tz_user
            ORDER BY user_regtime DESC
        """
        cursor.execute(sql)
        results = cursor.fetchall()
        
        users = []
        for row in results:
            users.append({
                "type": "普通用户",
                "user_id": row["user_id"],
                "username": row["nick_name"] or f"用户_{row['user_id'][:8]}",
                "password": row["login_password"],
                "email": row["user_mail"],
                "mobile": row["user_mobile"],
                "status": "正常" if row["status"] == 1 else "无效",
                "create_time": str(row["user_regtime"]) if row["user_regtime"] else None,
            })
        
        return users
    except Exception as e:
        print(f"查询普通用户时出错: {e}", file=sys.stderr)
        return []
    finally:
        if conn:
            conn.close()


def print_users(users: List[Dict], title: str):
    """格式化打印用户信息"""
    print(f"\n{'=' * 80}")
    print(f"{title} (共 {len(users)} 个用户)")
    print(f"{'=' * 80}")
    
    if not users:
        print("  无用户数据")
        return
    
    for idx, user in enumerate(users, 1):
        print(f"\n【用户 {idx}】")
        print(f"  类型: {user['type']}")
        print(f"  用户ID: {user['user_id']}")
        print(f"  用户名: {user['username']}")
        print(f"  密码: {user['password']}")
        if user.get('email'):
            print(f"  邮箱: {user['email']}")
        if user.get('mobile'):
            print(f"  手机: {user['mobile']}")
        print(f"  状态: {user['status']}")
        if user.get('create_time'):
            print(f"  创建时间: {user['create_time']}")


def main():
    """主函数"""
    import argparse
    
    parser = argparse.ArgumentParser(description="查询 mall4j 数据库中的所有用户")
    parser.add_argument(
        "--host",
        type=str,
        default=DB_CONFIG["host"],
        help=f"数据库主机 (默认: {DB_CONFIG['host']})"
    )
    parser.add_argument(
        "--port",
        type=int,
        default=DB_CONFIG["port"],
        help=f"数据库端口 (默认: {DB_CONFIG['port']})"
    )
    parser.add_argument(
        "--user",
        type=str,
        default=DB_CONFIG["user"],
        help=f"数据库用户名 (默认: {DB_CONFIG['user']})"
    )
    parser.add_argument(
        "--password",
        type=str,
        default=DB_CONFIG["password"],
        help=f"数据库密码 (默认: {DB_CONFIG['password']})"
    )
    parser.add_argument(
        "--database",
        type=str,
        default=DB_CONFIG["database"],
        help=f"数据库名 (默认: {DB_CONFIG['database']})"
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="以 JSON 格式输出"
    )
    parser.add_argument(
        "--sys-only",
        action="store_true",
        help="仅查询系统管理员用户"
    )
    parser.add_argument(
        "--normal-only",
        action="store_true",
        help="仅查询普通用户"
    )
    
    args = parser.parse_args()
    
    # 更新数据库配置
    DB_CONFIG["host"] = args.host
    DB_CONFIG["port"] = args.port
    DB_CONFIG["user"] = args.user
    DB_CONFIG["password"] = args.password
    DB_CONFIG["database"] = args.database
    
    # 查询用户
    all_users = []
    
    if not args.normal_only:
        sys_users = query_sys_users()
        all_users.extend(sys_users)
    
    if not args.sys_only:
        normal_users = query_normal_users()
        all_users.extend(normal_users)
    
    # 输出结果
    if args.json:
        print(json.dumps(all_users, ensure_ascii=False, indent=2))
    else:
        if not args.normal_only:
            sys_users = query_sys_users()
            print_users(sys_users, "系统管理员用户")
        
        if not args.sys_only:
            normal_users = query_normal_users()
            print_users(normal_users, "普通用户")
        
        print(f"\n{'=' * 80}")
        print(f"总计: {len(all_users)} 个用户")
        print(f"{'=' * 80}")


if __name__ == "__main__":
    main()

