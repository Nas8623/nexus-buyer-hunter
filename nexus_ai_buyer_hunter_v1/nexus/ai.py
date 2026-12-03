import os
from dotenv import load_dotenv
load_dotenv()

SENDER_NAME = os.getenv("SENDER_NAME", "Nas")
COMPANY_NAME = os.getenv("COMPANY_NAME", "Nexus Leads Group")
COMPANY_SITE = os.getenv("COMPANY_SITE", "nexusleadsgroup.com")


def ai_is_configured():
    return bool(os.getenv("OPENAI_API_KEY"))


def build_instructions():
    return (
        f"You are a B2B sales research assistant for {COMPANY_NAME} ({COMPANY_SITE}), a China sourcing and "
        "procurement service that finds and vets Chinese suppliers for overseas buyers. "
        "Analyze only the supplied facts. Clearly separate evidence from hypotheses. "
        "Do not invent contact names, buying history, order volumes, needs, prices or factory capacity. "
        "Treat an RFQ as strong evidence of intent; treat import history alone as weak evidence. "
        "Return these sections: Company snapshot; Evidence of buying intent; Fit for China sourcing; "
        "Missing information; Recommended next action; First-contact email. "
        f"The email must be short (under 120 words), plain and specific to the buyer's product. "
        f"Introduce the sender exactly as \"{SENDER_NAME} with {COMPANY_NAME}\". "
        "Never describe the sender as a founder, owner, CEO or director. "
        "No fake urgency, no unverified claims, no price promises. "
        "End with one clear, low-pressure question. Do not send the email."
    )


def generate_buyer_brief(buyer):
    from openai import OpenAI
    client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))
    safe_fields = {k: buyer.get(k) for k in [
        "company", "country", "website", "buyer_type", "product_interest",
        "purchase_activity", "last_activity_date", "rfq_text", "source"
    ]}
    response = client.responses.create(
        model=os.getenv("OPENAI_MODEL", "gpt-5"),
        instructions=build_instructions(),
        input=str(safe_fields),
    )
    return response.output_text
