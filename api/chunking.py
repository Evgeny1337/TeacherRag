import os
from pathlib import Path

from docling_core.types.doc import TableItem, TextItem
from dotenv import load_dotenv
from rich import print as rprint

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_deepseek import ChatDeepSeek
from pydantic import SecretStr, BaseModel, Field, PositiveInt

from docling.document_converter import DocumentConverter


class IterChunk(BaseModel):
    id: int = Field(description="Id")
    text: str = Field(description="Содержимое")
    chunk_type: list = Field(description="Тип")

    def __str__(self):
        return f"{self.id} {self.text} {self.chunk_type}"



class StageCandidate(BaseModel):
    stage_name: str = Field(description="Каноничное короткое название этапа")
    is_junk: bool = Field(description="True если это не методический этап")
    evidence: str = Field(description="1 короткая цитата из текста, почему так")
    matched_known: str | None = Field(
        default=None,
        description="Если это синоним известного этапа — точное имя из known_stages",
    )

    def __str__(self):
        return self.stage_name


class StageDiscovery(BaseModel):
    stages: list[StageCandidate] = Field(default_factory=list)

    @staticmethod
    def _canon_name(stage: StageCandidate) -> str:
        return (stage.matched_known or stage.stage_name).strip().lower()

    def _merge(self, incoming: list[StageCandidate], *, prepend: bool = False) -> "StageDiscovery":
        seen = {self._canon_name(s) for s in self.stages}
        fresh = []
        for stage in incoming:
            if stage.is_junk:
                continue
            key = self._canon_name(stage)
            if key in seen:
                continue
            seen.add(key)
            fresh.append(stage)
        stages = [*fresh, *self.stages] if prepend else [*self.stages, *fresh]
        return StageDiscovery(stages=stages)

    def __bool__(self):
        return bool(self.stages)

    def __iter__(self):
        return iter(self.stages)

    def __str__(self):
        if not self.stages:
            return "Список пуст"
        return "\n\n".join(
            f"{i}. {stage}" for i, stage in enumerate(self.stages, start=1)
        )

    def __add__(self, other):
        if isinstance(other, StageDiscovery):
            return self._merge(other.stages)
        if isinstance(other, list) and all(
            isinstance(stage, StageCandidate) for stage in other
        ):
            return self._merge(other)
        return NotImplemented

    def __radd__(self, other):
        if isinstance(other, StageDiscovery):
            return self._merge(other.stages, prepend=True)
        if isinstance(other, list) and all(
            isinstance(stage, StageCandidate) for stage in other
        ):
            return self._merge(other, prepend=True)
        return NotImplemented


def get_chunks(file: Path, batch_size: int = 4000):
    converter = DocumentConverter()
    doc = converter.convert(file).document

    idx = 0
    structured_blocks: list[IterChunk] = []

    # Идём только по корневым элементам тела документа, чтобы не дублировать ячейки таблиц
    for item, _ in doc.iterate_items():
        # Пропускаем всё, что лежит внутри таблиц (мы обработаем таблицы целиком ниже)
        if item.parent and "/tables/" in str(item.parent.cref):
            continue

        if isinstance(item, TableItem):
            df = item.export_to_dataframe(doc=doc)
            for _, row in df.iterrows():
                cells = [
                    str(val).strip()
                    for val in row.values
                    if len(str(val).strip()) > 2
                ]
                if len(cells) >= 2:
                    structured_blocks.append(
                        IterChunk(
                            id=idx,
                            text=" | ".join(cells),
                            chunk_type=["table_row"]
                        )
                    )
                    idx += 1
        elif isinstance(item, TextItem):
            text = item.text.strip()
            if len(text) > 3:
                structured_blocks.append(
                    IterChunk(
                        id=idx,
                        text=text,
                        chunk_type=[item.label.value]
                    )
                )
                idx += 1
    chunk_batch = []
    iter_chunk = 0
    while iter_chunk < len(structured_blocks):
        chunk_str = str(structured_blocks[iter_chunk])
        ready_batch = "".join(chunk_batch)
        if ready_batch and len(chunk_str + ready_batch) > batch_size:
            yield ready_batch
            chunk_batch.clear()
        chunk_batch.append(chunk_str)
        iter_chunk += 1
    else:
        if chunk_batch:
            yield "".join(chunk_batch)



def plan_stage(
    chunks: str,
    known_stages: StageDiscovery,
    structured_llm
) -> StageDiscovery:
    system_prompt = """
        Ты методист по планированию уроков английского (и смежных языковых уроков).
    
        Тебе дают фрагменты плана урока (текст и/или строки таблицы) и список УЖЕ ИЗВЕСТНЫХ этапов (known_stages).
    
        Задача:
        1) Найти методические этапы урока, которые реально присутствуют во фрагментах.
        2) Отделить этапы от мусора и служебного оформления.
        3) Сопоставить найденное с known_stages: если смысл совпадает — использовать ТОЧНО имя из known_stages.
        4) Новое имя этапа предлагай ТОЛЬКО если такого типа активности ещё нет в known_stages.
    
        Что считать ЭТАПОМ:
        - Методическая фаза/тип активности: Warm-up, Lead-in, Vocabulary presentation,
          Controlled practice, Freer practice, Reading, Listening, Speaking, Writing,
          Feedback, Wrap-up, Homework discussion, Lesson metadata и т.п.
        - Короткое каноничное название на английском, без номера шага и без длинного описания.
    
        Что считать МУСОРОМ (не этап):
        - Роли и колонки таблицы: Teacher, Student, Students, T, S, Interaction, Procedure
        - Время/тайминг: 3 min, 5', Time, Timing
        - Нумерация, пустые/технические ячейки, повторы одних и тех же служебных слов
        - Детальное описание задания внутри уже понятного этапа (это содержание, не новый этап)
        - Случайные обрывки без методического смысла
    
        Правила именования:
        - Не создавай синонимы к known_stages (не "Warm up", если есть "Warm-up").
        - Не дроби один этап на много вариантов из-за формулировок в разных строках.
        - Верни УНИКАЛЬНЫЙ список кандидатов по данным фрагментам.
        - Не размечай каждый блок отдельно и не пересказывай весь текст.
        - Для каждого кандидата укажи: stage_name, is_junk, matched_known (или null), evidence (одна короткая цитата).
    
        Если фрагменты неоднозначны — лучше is_junk=true, чем выдумать этап.
    """

    user_prompt = f"""
        known_stages:
        {known_stages}
        Фрагменты (батч):
        {chunks}
    """

    messages = [
       SystemMessage(content=system_prompt),
       HumanMessage(content=user_prompt),
    ]
    stage_discovery: StageDiscovery = structured_llm.invoke(messages)

    return stage_discovery


def main():
    load_dotenv()
    api_key = os.environ.get("API_KEY", None)
    llm = ChatDeepSeek(
        model="deepseek-chat",
        temperature=0.0,
        max_tokens=8192,
        api_key=SecretStr(api_key if api_key else ""),
    )
    structured_llm = llm.with_structured_output(StageDiscovery)
    chunks = get_chunks(Path("./test.docx"))
    stages_test = StageDiscovery()
    for chunk in chunks:
        stages_test += plan_stage(chunk, stages_test, structured_llm)
        # rprint(f"Всего блоков: {len(chunks)}")
    print(stages_test)
    # rprint(plan_stages([c["text"] for c in chunks], {}))


if __name__ == "__main__":
    main()
