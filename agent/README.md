# The Dubash agent in Sarvam Voice Agents

Everything needed to create the agent. Nothing here is secret.

1. Create an agent and paste [system_prompt.md](system_prompt.md) as its instructions. Use [greeting.json](greeting.json) as the greeting, in both languages.
2. Add these variables, all text: `conversation_id`, `user_name`, `supplier_name`, `start_language`, `item`, `quantity`, `need`, `price_name`, `day_name`, `needed_by`, `today`, `shareable_facts`, `last_price_rupees`, `tool_token`. Hide `conversation_id` and `tool_token` from the model.
3. Use these settings: Hindi and English, language switching on, interruptions on, medium sound sensitivity, relaxed eagerness to respond (so a short pause does not end their turn), temperature 0.3 and no background sound.
4. Add the HTTP tools below. Each is a `POST` to `PUBLIC_BASE_URL/tools/<name>` with the header `X-Dubash-Token`, whose value is the variable `tool_token`.
5. Commit the version, and put the agent's ID in `SARVAM_APP_ID`. The latest committed version is used.

[tools.json](tools.json) describes each tool and its values. Every tool also sends `conversation_id` from the variable. Send the reply's fields back to the agent.

| Tool | Values the model fills in |
| --- | --- |
| `record_offer` | `price_rupees`, `quantity`, `delivery_date`, `confirmed`, `final`, `original_words` |
| `save_best_time` | `time` |
| `request_human` | `reason` |
| `finish_conversation` | `outcome`: `offer`, `no_offer`, `busy`, `human` or `recording_refused` |

`confirm_terms` belongs only to the separate confirming agent, which is not made yet.
