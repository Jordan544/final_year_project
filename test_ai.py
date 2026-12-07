from google import genai
from google.genai import types

# 1. Configure the Client (New SDK style)
API_KEY = "AQ.Ab8RN6L_xKDTX0vjUZpO36Z3zeLs-WHa_FrkwGFdV_RgdCIwMQ"
client = genai.Client(api_key=API_KEY)

# 2. Define the Persona (System Prompt)
system_instruction = """
You are Dev-iQ, the official AI assistant for the UICT ECAMS Portal.
Your job is to help students understand the Living-Out Allowance process.
Keep your answers short, polite, and direct.
If a student asks about their personal application status, tell them you can check it if they ask.
Never invent fake fees or policies.
"""

# 3. Define the Model and Configuration
# Using gemini-3.8-flash, which is the current stable model
model_name = "gemini-3.8-flash"

# 4. Start a Chat Session
chat = client.chats.create(
    model=model_name,
    config=types.GenerateContentConfig(
        system_instruction=system_instruction,
        temperature=0.3, # Keep it focused
    )
)

# 5. Test it with a question
print("Dev-iQ is thinking...")
response = chat.send_message("Hello! How do I upload my fee ledger?")
print("\nDev-iQ says:")
print(response.text)

# 6. Ask a follow-up to test memory
print("\nYou: What about my application status?")
response2 = chat.send_message("What about my application status?")
print("\nDev-iQ says:")
print(response2.text)