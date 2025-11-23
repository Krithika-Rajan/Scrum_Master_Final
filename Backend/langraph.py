# langgraph_agent.py
import asyncio
import os
from dotenv import load_dotenv
import google.generativeai as genai
from langchain_mcp_adapters.client import MultiServerMCPClient
from langgraph.prebuilt import create_react_agent
from langchain_google_genai import ChatGoogleGenerativeAI

load_dotenv()
genai.configure(api_key=os.getenv("GOOGLE_API_KEY"))

async def main():
    # Read Slack MCP endpoint from environment
    client = MultiServerMCPClient({
    "slack": {
        "url": "http://localhost:8001/sse",
        "transport": "sse",
    },
    "jira": {
        "url": "http://localhost:3000/sse",
        "transport": "sse",
    },
})


    # Fetch tools from Slack MCP
    tools = await client.get_tools()

    # Create LangGraph agent using Gemini model
    agent = create_react_agent(
        ChatGoogleGenerativeAI(model="gemini-2.5-flash"),
        tools
    )

    # Prompt the agent
    prompt = input("Enter your instruction for the agent: ")

    # Invoke the agent
    response = await agent.ainvoke(
        {"messages": [{"role": "user", "content": prompt}]}
    )

    # Print final answer
    messages = response.get("messages") if isinstance(response, dict) else None
    if messages and len(messages) > 0:
        last = messages[-1]
        content = getattr(last, "content", None) or last.get("content")
        print("\n**Agent Response:**")
        print(content)
    else:
        print("\n**Agent Response (raw):**")
        print(response)

if __name__ == "__main__":
    asyncio.run(main())
