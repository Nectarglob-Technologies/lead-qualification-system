"""The conversation agent (Step 17a): pure logic, no database.

    state.py       what the agent remembers between messages (lq.conversation.agent_state)
    setup.py       the questions setup and the known answers, as plain data
    signals.py     stop / wrong number / not interested / wants a person (fixed word lists)
    understand.py  reads a student message: rules first, then one AI call if needed
    planner.py     which question comes next
    replies.py     the fixed phrases the agent says (English and Hindi)
    flow.py        one student message in, the agent's reply out (the step graph)

The database work (loading the setup, saving answers, eligibility, lead status) is done by
app/services/conversation_service.py through the small `Ports` interface in flow.py, so every
step here can be tested without PostgreSQL.
"""
