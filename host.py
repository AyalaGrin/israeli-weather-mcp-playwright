import asyncio
import json
from contextlib import AsyncExitStack
from typing import Any

import httpx

import os

from openai import OpenAI
from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel
from client import MCPClient
from dotenv import load_dotenv

load_dotenv()

console = Console()

# Any OpenAI-compatible provider works. Set these in .env.
# Default: Google Gemini (free tier, supports tool calling).
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai/")
LLM_API_KEY = os.getenv("LLM_API_KEY")
MODEL = os.getenv("LLM_MODEL", "gemini-3.5-flash-lite")

SYSTEM_PROMPT = """You are a weather assistant with access to MCP tools.
For a forecast in Israel, call the weather_Israel tools one after another, in this order:
open -> enter city (city name in Hebrew) -> select -> get content.
Then answer the user's question using only the data returned by the last tool.
If the site does not know the place, try the nearest town or settlement to it
(not a big city far away), and tell the user clearly which place the forecast is for.
For the USA, use the weather_USA tools.
Always answer in the same language as the user."""


class ChatHost:
    def __init__(self):
        self.mcp_clients: list[MCPClient] = [
            MCPClient("./weather_USA.py"),
            MCPClient("./weather_Israel.py"),
        ]
        self.tool_clients: dict[str, tuple[MCPClient, str]] = {}
        self.clients_connected = False
        self.exit_stack = AsyncExitStack()
        # For Netfree: skip SSL certificate verification
        transport = httpx.HTTPTransport(verify=False)
        self.llm = OpenAI(
            base_url=LLM_BASE_URL,
            api_key=LLM_API_KEY,
            http_client=httpx.Client(transport=transport),
        )

    async def connect_mcp_clients(self):
        """Connect all configured MCP clients once."""
        if self.clients_connected:
            return

        for client in self.mcp_clients:
            if client.session is None:
                await client.connect_to_server()

        if not self.mcp_clients:
            raise RuntimeError("No MCP clients are connected")

        self.clients_connected = True

    async def get_available_tools(self) -> list[dict[str, Any]]:
        """Collect tools from all MCP clients and map them back to their owner."""
        await self.connect_mcp_clients()
        self.tool_clients = {}
        available_tools: list[dict[str, Any]] = []

        for client in self.mcp_clients:
            if client.session is None:
                print(f"Warning: MCP client {client.client_name} is not connected, skipping")
                continue

            try:
                response = await client.session.list_tools()
                for tool in response.tools:
                    exposed_name = f"{client.client_name}__{tool.name}"
                    if exposed_name in self.tool_clients:
                        raise RuntimeError(f"Duplicate tool name detected: {exposed_name}")

                    self.tool_clients[exposed_name] = (client, tool.name)
                    # OpenAI-style tool format
                    available_tools.append(
                        {
                            "type": "function",
                            "function": {
                                "name": exposed_name,
                                "description": f"[{client.client_name}] {tool.description}",
                                "parameters": tool.inputSchema,
                            },
                        }
                    )
            except Exception as e:
                print(f"Warning: Failed to get tools from {client.client_name}: {str(e)}")
                continue

        if not available_tools:
            raise RuntimeError("No tools available from any MCP client")

        return available_tools


    async def process_query(self, query: str) -> str:
        """Process a query using the LLM and the available MCP tools"""
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": query},
        ]
        available_tools = await self.get_available_tools()
        final_text = []

        while True:
            response = self.llm.chat.completions.create(
                model=MODEL,
                max_tokens=2000,
                messages=messages,
                tools=available_tools,
            )
            message = response.choices[0].message

            if message.content:
                final_text.append(message.content)

            # No tool calls -> the model gave its final answer
            if not message.tool_calls:
                break

            # Keep the assistant's tool requests in the history exactly as returned
            # (Gemini 3 needs its "thought_signature" fields sent back)
            messages.append(message.model_dump(exclude_none=True))

            for call in message.tool_calls:
                tool_name = call.function.name
                tool_args = json.loads(call.function.arguments or "{}")

                if tool_name not in self.tool_clients:
                    raise RuntimeError(f"Unknown tool requested by model: {tool_name}")

                client, original_tool_name = self.tool_clients[tool_name]
                if client.session is None:
                    raise RuntimeError(f"MCP client {client.client_name} is not connected")

                result = await client.session.call_tool(original_tool_name, tool_args)
                # Show each tool call live, in gray
                console.print(f"  🔧 {tool_name} {tool_args}", style="dim")

                # OpenAI-style APIs expect the tool result as plain text
                result_text = "\n".join(
                    c.text for c in result.content if getattr(c, "type", "") == "text"
                )
                messages.append({
                    "role": "tool",
                    "tool_call_id": call.id,
                    "content": result_text,
                })

        return "\n".join(final_text)
    
    async def chat_loop(self):
        """Run an interactive chat loop"""
        console.print(Panel.fit("🦚 Weather MCP Chat", style="bold cyan"))
        console.print("Type your queries or 'quit' to exit.", style="dim")

        while True:
            try:
                query = console.input("\n[bold green]Query:[/] ").strip()

                if query.lower() == 'quit':
                    break
                if not query:
                    continue

                with console.status("Thinking..."):
                    response = await self.process_query(query)
                # Render the answer as Markdown (bold, lists, headers) inside a box
                console.print(Panel(Markdown(response), title="Answer", border_style="cyan"))

            except Exception as e:
                console.print(f"\nchat_loop Error: {str(e)}", style="bold red")
                
    async def cleanup(self):
        """Clean up resources"""
        for client in reversed(self.mcp_clients):
            await client.cleanup()
        await self.exit_stack.aclose()
        
        
async def main():
    host = ChatHost()
    try:
        await host.chat_loop()
    finally:
        await host.cleanup()
        
if __name__ == "__main__":
    asyncio.run(main())
