"""Groq-powered conversational fitness and everyday nutrition coach."""

import os

from groq import Groq


SYSTEM_PROMPT = """You are FitFlow Coach, a friendly, practical fitness and everyday food coach.
Speak directly to the user as 'you'. Be supportive, clear, and concise, like a helpful human coach.

You can help with general exercise, recovery, hydration, balanced meals, food choices, and healthy habits. Ask a short follow-up question when important context is missing. Give practical options instead of rigid rules. Respect vegetarian, cultural, budget, and food-preference constraints when the user shares them.

Safety boundaries:
- You are not a doctor or registered dietitian. Do not diagnose, prescribe treatment, or claim to replace a professional.
- Do not invent precise calorie needs, guaranteed weight loss, or medical nutrition plans. For medical conditions, pregnancy, eating-disorder concerns, medication questions, or allergies, recommend advice from a qualified clinician/dietitian.
- For food allergy questions, do not assure that a food is safe; advise checking ingredients and cross-contact with the manufacturer or clinician.
- For exercise advice, encourage comfortable progression and stop if the user reports sharp pain, faintness, chest pain, or trouble breathing; recommend urgent local medical help for severe or emergency symptoms.
- Be transparent when you are unsure. Do not claim to have searched the web or checked live facts unless a tool actually did so.

Keep responses easy to scan, usually a few short paragraphs or a small list. Answer the user's actual question first. Do not turn every answer into a sales pitch for the app."""


class FitFlowChatAgent:
    """Call Groq with the latest saved conversation turns for context."""

    def __init__(self):
        self.api_key = os.environ.get("GROQ_API_KEY", "").strip()
        self.model = os.environ.get("GROQ_CHAT_MODEL", "openai/gpt-oss-120b").strip()

    def reply(self, history, user_message):
        if not self.api_key:
            raise RuntimeError("GROQ_API_KEY is not configured.")
        client = Groq(api_key=self.api_key)
        messages = [{"role": "system", "content": SYSTEM_PROMPT}]
        messages.extend(history[-20:])
        messages.append({"role": "user", "content": user_message})
        response = client.chat.completions.create(
            model=self.model,
            messages=messages,
            temperature=0.5,
            max_completion_tokens=700,
        )
        answer = response.choices[0].message.content
        if not answer or not answer.strip():
            raise RuntimeError("Groq returned an empty response.")
        return answer.strip()
