from beanie import PydanticObjectId
from fastapi import APIRouter, BackgroundTasks, status

from app.modules.auth.dependencies import CurrentUserDep
from app.modules.questions import bank, service
from app.modules.questions.models import Question
from app.modules.questions.schemas import Answer, AskIn, NoMetric, QuestionOut

router = APIRouter(prefix="/questions", tags=["questions"])


def _out(question: Question, label: str) -> QuestionOut:
    return QuestionOut(
        id=str(question.id),
        text=question.text,
        metric=label,
        variants=question.variants,
        status="approved" if question.status == "approved" else "suggested",
    )


@router.get("", summary="Approved and suggested questions")
async def list_questions(user: CurrentUserDep, tasks: BackgroundTasks) -> list[QuestionOut]:
    if await bank.is_outdated(user.company_id):
        tasks.add_task(bank.sync, user.company_id)
    return [_out(*found) for found in await bank.list_questions(user.company_id)]


@router.post("/ask", summary="Answer with an approved question, or say there is none")
async def ask(user: CurrentUserDep, body: AskIn) -> Answer | NoMetric:
    return await service.ask(user.company_id, body.text)


@router.post("/{question_id}/approve", summary="Approve a suggested question")
async def approve(user: CurrentUserDep, question_id: PydanticObjectId) -> QuestionOut:
    question = await bank.approve(user.company_id, question_id)
    labels = {q.id: label for q, label in await bank.list_questions(user.company_id)}
    return _out(question, labels.get(question.id, ""))


@router.delete(
    "/{question_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Dismiss a question"
)
async def dismiss(user: CurrentUserDep, question_id: PydanticObjectId) -> None:
    await bank.dismiss(user.company_id, question_id)
