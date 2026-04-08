from mcp.server.fastmcp import FastMCP
import datetime
import urllib.request

# 初始化一個 FastMCP 伺服器
mcp = FastMCP("my-basic-mcp-server")

# 建立一個簡單的 Tool (工具)，可以讓模型呼叫此函數
@mcp.tool()
def calculate_sum(a: int, b: int) -> int:
    """將兩個數字相加並回傳結果"""
    return a + b

# 建立一個 Resource (資源)，提供一些伺服器上的資料讓模型讀取
@mcp.resource("greeting://message")
def get_greeting() -> str:
    """取得簡單的歡迎訊息"""
    return "Hello from your new MCP server!"

@mcp.tool()
def get_current_time() -> str:
    """取得伺服器目前的時間與日期"""
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

@mcp.tool()
def fetch_website_preview(url: str) -> str:
    """抓取簡單的網頁 HTML 原始碼 (前1000字元)，可用來檢查網頁內容"""
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        with urllib.request.urlopen(req, timeout=5) as response:
            html = response.read().decode('utf-8')
            return html[:1000] + "...\n(截斷)" if len(html) > 1000 else html
    except Exception as e:
        return f"無法抓取該網頁: {e}"

@mcp.resource("system://status")
def get_system_status() -> str:
    """取得伺服器的模擬狀態資訊"""
    return '{"status": "OK", "cpu_load": "12%", "memory_free": "4.2GB", "version": "1.0.0"}'

@mcp.prompt()
def code_review(code_snippet: str) -> str:
    """自動為給定的程式碼產生檢查與重構建議的提示詞"""
    return f"""
你現在是一位資深的 Python 架構師。請審查以下程式碼，並指出：
1. 潛在的 Bug 或錯誤
2. 命名規範與可讀性建議
3. 效能優化的可能性

以下是需要審查的程式碼：
```python
{code_snippet}
```
"""
# 主程式進入點
if __name__ == "__main__":
    # 以 stdio 模式執行伺服器 (標準輸入/輸出模式，適合被其他應用程式啟動與通訊)
    mcp.run()
