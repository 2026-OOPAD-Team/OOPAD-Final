from dataclasses import dataclass


@dataclass(frozen=True)   # frozen=True makes it immutable — satisfies the test
class GradeDistribution:
    year: str
    a_plus_rate: float
    a_rate: float
    b_rate: float
    c_or_lower_rate: float

    def above_a_rate(self) -> float:
        return self.a_plus_rate+self.a_rate

    def is_grade_friendly(self, threshold: float = 0.40) -> bool:
        return self.above_a_rate()>threshold

    def to_chart_dict(self) -> dict:
        return {"A+":round(self.a_plus_rate*100),"A":round(self.a_rate*100),
                "B":round(self.b_rate*100),"C以下":round(self.c_or_lower_rate*100)}

