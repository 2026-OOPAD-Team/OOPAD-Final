
import jieba
from keybert import KeyBERT


class MLService:
    _model = None

    # Refactor: Move static configuration to class constants
    # This keeps the apply logic "thin" and easier to cover with tests.
    CUSTOM_WORDS = [
        "資工系", "數學系", "3學分", "三學分", "2學分", "兩學分", "二學分",
        "必修", "選修", "通識", "第一節", "週一", "週二", "週三",
        "週四", "週五", "週六", "週日", "上午", "下午", "晚上", "高評價"
    ]

    MAPPING_RULES = {
        "credits": {3: ["3學分", "三學分"], 2: ["2學分", "兩學分", "二學分"], 1: ["1學分"]},
        "day": {1: ["週一", "星期一"], 2: ["週二"], 3: ["週三"], 4: ["週四"], 5: ["週五"]},
        "department": {"cs": ["資工系", "資工"], "math": ["數學系"]},
        "category": {"required": ["必修"], "elective": ["選修"], "general": ["通識"]},
        "min_rating": {4.0: ["評價4", "高評價", "好評"]},
        "periods": {
            (1, 2, 3, 4): ["上午", "早上", "早課"],
            (5, 6, 7, 8): ["下午", "午後"],
            (9, 10): ["晚上", "夜間"],
        },
    }

    @classmethod
    def get_model(cls):
        if cls._model is None:
            cls._model = KeyBERT(model='paraphrase-multilingual-MiniLM-L12-v2')
        return cls._model

    @classmethod
    def extract_params(cls, doc: str) -> dict:
        """Refactored extraction logic to improve test coverage."""
        kw_model = cls.get_model()

        # 1. Initialization: Only add words if they haven't been added
        for word in cls.CUSTOM_WORDS:
            jieba.add_word(word)

        segmented_doc = " ".join(jieba.cut(doc))
        keywords = kw_model.extract_keywords(segmented_doc, top_n=10)

        parsed = {}
        for kw, score in keywords:
            if score < 0.3:
                continue
            for field, rule_map in cls.MAPPING_RULES.items():
                for target_val, synonyms in rule_map.items():
                    if any(syn in kw for syn in synonyms):
                        parsed[field] = target_val

        # Direct scan for day/periods — these are common words that score low in KeyBERT
        for field in ("day", "periods"):
            if field in parsed:
                continue
            for target_val, synonyms in cls.MAPPING_RULES[field].items():
                if any(syn in doc for syn in synonyms):
                    parsed[field] = target_val
                    break

        return parsed

# if __name__ == "__main__":
#     query="週五下午的課"
#     result = MLService.extract_params(query)
#     print(result)
