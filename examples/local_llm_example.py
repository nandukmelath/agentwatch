"""Example: Local LLMs (Ollama / LM Studio) with agentwatch

Start agentwatch targeting your local server:
    python agentwatch.py --target http://localhost:11434  # Ollama
    python agentwatch.py --target http://localhost:1234   # LM Studio

Then run this script.
"""
from openai import OpenAI

# Point to agentwatch (which forwards to your local LLM)
client = OpenAI(
    base_url="http://localhost:7474/v1",
    api_key="local"  # any string works for local models
)

response = client.chat.completions.create(
    model="llama3.2",  # or whatever model you have loaded
    messages=[{"role": "user", "content": "What is the capital of France?"}]
)
print(response.choices[0].message.content)
