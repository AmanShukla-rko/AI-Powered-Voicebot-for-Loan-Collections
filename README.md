# AI-Powered Voicebot for Loan Collections

## About the Project

This project is an AI-powered voicebot designed to handle loan collection calls automatically. It calls customers with overdue EMIs, talks to them in a natural way, understands their responses, and helps them with the next steps.

The voicebot uses an LLM to understand customer replies and handle different situations, such as when a customer agrees to pay, cannot pay, disputes the amount, or has already made the payment.

## Features

- Makes automated outbound calls using Vapi.
- Understands customer responses using an LLM.
- Verifies customer identity before sharing loan details.
- Records payment commitments and expected payment dates.
- Sends payment links through API integrations.
- Handles disputes, already-paid cases, wrong numbers, and callback requests.
- Supports English and Hindi conversations.
- Handles do-not-call requests and routes complex cases for human support.

## Tech Stack

- **Language:** Python
- **Backend:** FastAPI
- **Voice Platform:** Vapi
- **AI:** Large Language Models (LLMs)
- **Integration:** REST APIs and Webhooks
- **Voice Processing:** Speech-to-Text (STT) and Text-to-Speech (TTS)

## How It Works

1. The voicebot starts an outbound call to the customer.
2. It introduces itself and explains the reason for the call.
3. It verifies the customer's identity before sharing account details.
4. After verification, it discusses the overdue EMI and understands the customer's response.
5. Based on the response, it records a payment commitment, sends a payment link, or routes the case for further support.
6. The call outcome is saved for future reference.

## Project Goal

The main goal is to reduce manual work in loan collection calls and make customer communication easier through an AI-based voice system.
