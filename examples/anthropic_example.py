"""Example: Anthropic SDK with agentwatch"""
import anthropic

# One line change
client = anthropic.Anthropic(
    base_url="http://localhost:7474",  # agentwatch proxy
    api_key="your-anthropic-key-here"
)

response = client.messages.create(
    model="claude-sonnet-4-5",
    max_tokens=1024,
    messages=[{"role": "user", "content": "Explain prompt caching in one paragraph."}]
)
print(response.content[0].text)
