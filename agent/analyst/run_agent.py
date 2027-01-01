"""Every question's one way through, for the chat page and the command line alike.

Messages sent while an answer is being worked on come through here too (steer, stop), so every message
passes the same input guard. Claude Agent SDK: https://code.claude.com/docs/en/agent-sdk/quickstart
"""

import asyncio
import datetime as dt
import sys
from collections.abc import AsyncIterator

from claude_agent_sdk import ClaudeSDKClient, Message, ResultMessage, UserMessage

from analyst.catalog import read_catalog
from analyst.chat.live import LiveAnswer, TooLate
from analyst.chat.sessions import NotOwner
from analyst.context import Context, shared
from analyst.guard.question import Refused, check_question
from analyst.options import agent_options, session_state
from analyst.reply.turns import TurnBuilder
from analyst.rows import QueryError
from app.contract import Answer, Usage

COMMAND_LINE = "command-line"
NOT_FOUND = "this chat was not found"


async def run_agent(
    question: str, chat_id: str, user: str, context: Context | None = None
) -> AsyncIterator[Answer]:
    """Yield the answer as it grows, one question at a time per chat.

    1. The released data and definitions, and the chat's session: another user's chat ends here, and a
       chat begun on older data starts fresh.
    2. The input guard labels the question while the agent starts; a refusal sends the agent nothing.
    3. The agent answers in the chat's session; while it works, its owner can steer or stop it.
    4. The finished turn is saved with the chat's session, usage and facts.
    """
    context = context or shared()
    async with context.sessions.lock(chat_id):
        context.decisions.new_question()
        async for turn in _answer(question, chat_id, user, context):
            yield turn


async def steer(chat_id: str, user: str, message: str, context: Context | None = None) -> None:
    """Send a message into the chat's running answer, once the input guard has let it through."""
    context = context or shared()
    live = context.live.owned(chat_id, user)
    if not live.taking_follow_ups:
        raise TooLate(chat_id)
    refusal, _ = await check_question(message, context)
    if refusal:
        raise Refused(refusal)
    await live.steer(message)


async def stop(chat_id: str, user: str, context: Context | None = None) -> None:
    await (context or shared()).live.owned(chat_id, user).stop()


async def _answer(question: str, chat_id: str, user: str, context: Context) -> AsyncIterator[Answer]:
    try:
        catalog = await read_catalog(context.warehouse, context.lake)
        saved, note = context.sessions.lookup(chat_id, user, session_state(context, catalog))
    except QueryError as error:
        yield Answer(blocked=str(error))
        return
    except NotOwner:
        yield Answer(blocked=NOT_FOUND)
        return

    settings = context.settings
    prompt = saved.prompt(question, catalog.dates(dt.datetime.now(context.lake.zone)))
    traces_dir = settings.data_dir / "traces" if settings.traces else None
    results = context.results.of(chat_id)
    builder = TurnBuilder(prompt, note, saved.used, results, catalog.model, traces_dir)
    check = asyncio.create_task(check_question(question, context))
    result: ResultMessage | None = None
    async with ClaudeSDKClient(agent_options(context, catalog, results, saved.session_id)) as claude:
        refusal, cost_usd = await check
        if refusal:
            yield Answer(blocked=refusal, usage=Usage(cost_usd=cost_usd))
            return
        with context.live.running(chat_id, user, claude, builder.turn) as live:
            await claude.query(prompt)
            async for message in _messages(claude, live, settings.follow_up_wait_s):
                turn = builder.add(message)
                if isinstance(message, ResultMessage):
                    result = message
                    if live.pending and not turn.stopped:
                        builder.carry_on()
                yield turn

    if builder.turn.stopped:
        builder.finish_stopped()
    if result:
        answered = saved.answered(result, question, builder.turn, settings.facts_kept, settings.title_length)
        context.chats.record(chat_id, answered, question, builder.turn)
    yield builder.turn


async def _messages(
    claude: ClaudeSDKClient, live: LiveAnswer, follow_up_wait_s: float
) -> AsyncIterator[Message]:
    """The agent's messages for this question, including any turn a late follow-up starts.

    The stream ends at a result, unless a follow-up arrived too late for that turn: then it waits up
    to follow_up_wait_s for the turn that answers it. The CLI echoes each user message as it takes it
    in, which is how a follow-up stops waiting.
    """
    stream = aiter(claude.receive_messages())
    wait: float | None = None
    while True:
        try:
            message = await asyncio.wait_for(anext(stream), wait)
        except (StopAsyncIteration, TimeoutError):
            return
        if isinstance(message, UserMessage) and isinstance(message.content, str):
            live.taken_in(message.content)
        yield message
        if isinstance(message, ResultMessage):
            if live.turn.stopped or not live.pending:
                return
            wait = follow_up_wait_s
        else:
            wait = None


async def ask_once(question: str) -> None:
    """The command line keeps one chat, so a second run follows on from the first."""
    last = Answer()
    async for last in run_agent(question, COMMAND_LINE, COMMAND_LINE):
        pass
    print(f"Not answered: {last.blocked}." if last.blocked else last.text)
    print("\n".join([*last.choices, *(f"Warning: {warning}" for warning in last.warnings)]))
    for table in last.tables:
        print(f"\n{table.title or 'Result'} · {table.basis}\n{table.sql}")
    if last.usage:
        print(f"\n{len(last.steps)} steps · ${last.usage.cost_usd:.3f}")


if __name__ == "__main__":
    asyncio.run(ask_once(" ".join(sys.argv[1:])))
