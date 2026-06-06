"""Example: OpenAI SDK with agentwatch"""
from openai import OpenAI

# One line change — point to agentwatch proxy
client = OpenAI(
    base_url="http://localhost:7474/v1",
    api_key="your-real-api-key-here"  # forwarded transparently
)

# Everything else is exactly the same
response = client.chat.completions.create(
    model="gpt-4o-mini",
    messages=[
        {"role": "system", "content": "You are a helpful assistant."},
        {"role": "user", "content": "Write a Python function to merge two sorted lists."}
    ]
)
print(response.choices[0].message.content)
