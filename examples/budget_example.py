"""Example: Agent with hard budget + token limit

Start agentwatch with limits:
    python agentwatch.py --budget 0.50 --max-tokens 20000 --export session.json

Agent gets killed with HTTP 503 when limits are exceeded.
"""
import time
from openai import OpenAI

client = OpenAI(
    base_url="http://localhost:7474/v1",
    api_key="your-key-here"
)

# Simulated agent loop
for i in range(20):
    try:
        response = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "user", "content": f"Task {i}: Generate a 200-word paragraph about AI safety."}
            ]
        )
        print(f"Task {i}: {response.choices[0].message.content[:50]}...")
        time.sleep(0.5)
    except Exception as e:
        print(f"Agent stopped: {e}")
        break  # agentwatch returned 503 when budget exceeded
