import asyncio
import os
import json
from dotenv import load_dotenv

# 自動讀取目錄下的 .env 檔案
load_dotenv()

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from openai import AsyncOpenAI

# 1. 初始化 OpenAI 相容的客戶端 (指向 Gemini API)
# 請確保在環境變數或同目錄的 .env 檔案中設定了 GEMINI_API_KEY
api_key = os.environ.get("GEMINI_API_KEY")
if not api_key:
    print("錯誤：找不到 GEMINI_API_KEY，請先設定環境變數。")
    print("例如：$env:GEMINI_API_KEY='您的金鑰'")
    exit(1)

client = AsyncOpenAI(
    api_key=api_key,
    base_url="https://generativelanguage.googleapis.com/v1beta/openai/"
)

async def run_mcp_agent():
    print("初始化連線到 MCP 伺服器 (server.py)...")
    
    # 2. 設定如何啟動並連線到我們的 MCP 伺服器 (透過 stdio)
    server_params = StdioServerParameters(
        command="python",
        args=["server.py"],
        env=None
    )

    # 開始連線
    async with stdio_client(server_params) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            print("連線成功！\n")

            # 3. 從 MCP 伺服器取得所有的 Tools, Resources 和 Prompts
            mcp_tools_response = await session.list_tools()
            mcp_resources_response = await session.list_resources()
            mcp_prompts_response = await session.list_prompts()
            
            # 將 MCP 提供的工具轉換為 Gemini (OpenAI 相容) 能理解的格式
            gemini_tools = []
            for tool in mcp_tools_response.tools:
                gemini_tools.append({
                    "type": "function",
                    "function": {
                        "name": tool.name,
                        "description": tool.description,
                        "parameters": tool.inputSchema
                    }
                })

            # 新增一個內建的 Tool 讓 Gemini 能主動讀取 MCP Resource
            gemini_tools.append({
                "type": "function",
                "function": {
                    "name": "read_mcp_resource",
                    "description": "讀取 MCP Server 上的內部資源。如果使用者問到系統狀態、資源或設定檔，必須使用此工具抓取 URI。",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "uri": {"type": "string", "description": "要讀取的 Resource URI"}
                        },
                        "required": ["uri"]
                    }
                }
            })

            print(f"已載入 {len(mcp_tools_response.tools)} 個外部工具、{len(mcp_resources_response.resources)} 個資源和 {len(mcp_prompts_response.prompts)} 個提示詞範本。\n")
            print("💡 輸入 /help 查看可用指令與功能清單，輸入 /quit 離開。\n")

            # 將 Resource 清單加進 System Prompt，讓 Gemini 知道有哪些資源 URI 可以讀
            resource_list_text = "\n".join([f"- {res.name} (URI: {res.uri})" for res in mcp_resources_response.resources])
            sys_msg = f"你是一個有用的 AI 助手，現在連接到了 MCP 伺服器。你有以下資源可使用 `read_mcp_resource` 工具讀取：\n{resource_list_text}"
            
            # 4. 開始與使用者的 CLI 聊天迴圈
            messages = [{"role": "system", "content": sys_msg}]
            
            while True:
                user_msg = input("\n您：").strip()
                if not user_msg:
                    continue
                
                # 處理指令
                if user_msg.lower() in ['/exit', '/quit']:
                    print("系統：再見！")
                    break
                elif user_msg.lower() == '/help':
                    print("\n=== 可用的系統功能 ===")
                    print("【Tools (會由 AI 自動呼叫)】")
                    for t in mcp_tools_response.tools: print(f" - {t.name}: {t.description}")
                    print("\n【Resources (AI 可用 read_mcp_resource 讀取)】")
                    for r in mcp_resources_response.resources: print(f" - {r.name} (URI: {r.uri})")
                    print("\n【Prompts (指令: /prompt <名稱> <參數>)】")
                    for p in mcp_prompts_response.prompts: print(f" - {p.name}: {p.description}")
                    print("======================\n")
                    continue
                elif user_msg.startswith('/prompt '):
                    parts = user_msg.split(' ', 2)
                    prompt_name = parts[1]
                    arg_val = parts[2] if len(parts) > 2 else ""
                    try:
                        # 粗略地將剩餘文字當作主要參數
                        p_info = next((p for p in mcp_prompts_response.prompts if p.name == prompt_name), None)
                        args_dict = {p_info.arguments[0].name: arg_val} if p_info and p_info.arguments else {}
                        p_res = await session.get_prompt(prompt_name, arguments=args_dict)
                        # 將 Prompt 內容送給 AI
                        user_msg = "\n".join([msg.content.text for msg in p_res.messages if hasattr(msg.content, 'text')])
                        print(f"系統：已自動套用 Prompt '{prompt_name}'\n")
                    except Exception as e:
                        print(f"呼叫 Prompt 失敗：{e}")
                        continue
                    
                messages.append({"role": "user", "content": user_msg})

                try:
                    # 發送請求給 Gemini
                    response = await client.chat.completions.create(
                        model="gemini-2.5-flash", # 或 gemini-2.5-pro
                        messages=messages,
                        tools=gemini_tools
                    )
                    
                    response_message = response.choices[0].message
                    messages.append(response_message)

                    # 5. 判斷 Gemini 是否決定要呼叫 Tool
                    if response_message.tool_calls:
                        for tool_call in response_message.tool_calls:
                            tool_name = tool_call.function.name
                            tool_args = json.loads(tool_call.function.arguments)
                            print(f"\n[AI 正在呼叫工具: {tool_name}({tool_args})]")
                            
                            # 實際執行 MCP 伺服器上的工具！
                            if tool_name == "read_mcp_resource":
                                # 特殊內部工具處理：讀取 Resource
                                mcp_result = await session.read_resource(tool_args.get("uri", ""))
                                result_text = "\n".join([c.text for c in mcp_result.contents])
                            else:
                                mcp_result = await session.call_tool(tool_name, tool_args)
                                result_text = "\n".join([c.text for c in mcp_result.content])
                                
                            print(f"[工具回傳結果長度: {len(result_text)} 字元]")
                            
                            # 將工具執行的結果加回對話紀錄中，讓 AI 繼續閱讀並回答
                            messages.append({
                                "role": "tool",
                                "tool_call_id": tool_call.id,
                                "name": tool_name,
                                "content": result_text
                            })
                            
                        # 第二次呼叫 AI，讓它根據工具的結果產生最終回應
                        final_response = await client.chat.completions.create(
                            model="gemini-2.5-flash",
                            messages=messages
                        )
                        final_text = final_response.choices[0].message.content
                        messages.append({"role": "assistant", "content": final_text})
                        print(f"\nAI：{final_text}")
                        
                    else:
                        # 如果 AI 沒有呼叫工具，就直接顯示它的文字回應
                        print(f"\nAI：{response_message.content}")

                except Exception as e:
                    print(f"與 Gemini 通訊時發生錯誤: {e}")

if __name__ == "__main__":
    # Windows 上如果遇到 event loop 相關問題，可以加上這一行：
    # asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(run_mcp_agent())
