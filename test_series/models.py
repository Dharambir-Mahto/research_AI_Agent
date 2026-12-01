"""
Data models and constants for UPSC Test Series with RAG.
"""
from dataclasses import dataclass, field, asdict
from typing import List, Dict, Optional, Any
from datetime import datetime
import uuid

# UPSC Subject Definitions
UPSC_SUBJECTS = {
    "Indian_Polity": {
        "id": "Indian_Polity",
        "display_name": "Indian Polity & Governance",
        "icon": "⚖️",
        "color": "indigo",
        "description": "Constitution, Preamble, Fundamental Rights, Parliament, Judiciary, Federalism, and Governance mechanisms.",
        "topics": ["Constitutional Framework", "Fundamental Rights", "Directive Principles", "Parliament of India", "Judicial Architecture", "Constitutional Bodies"]
    },
    "History": {
        "id": "History",
        "display_name": "History of India & National Movement",
        "icon": "🏛️",
        "color": "amber",
        "description": "Ancient India, Indus Valley, Mauryas, Guptas, Medieval Sultanates, Mughal Empire, and Modern Freedom Movement.",
        "topics": ["Indus Valley & Vedic Period", "Mauryan & Gupta Empires", "Delhi Sultanate & Mughals", "British Colonization & Drain of Wealth", "Gandhian Freedom Movements"]
    },
    "Geography": {
        "id": "Geography",
        "display_name": "Indian & World Geography",
        "icon": "🌍",
        "color": "cyan",
        "description": "Physical Geography, Geomorphology, Climatology, Monsoon dynamics, Drainage systems, Soils, and Mineral distribution.",
        "topics": ["Plate Tectonics & Continental Drift", "Atmospheric Circulation & Monsoons", "Himalayan & Peninsular Rivers", "Soil Classification & Agriculture", "Mineral Resources"]
    },
    "Economy": {
        "id": "Economy",
        "display_name": "Indian Economy & Development",
        "icon": "📈",
        "color": "emerald",
        "description": "Macroeconomics, National Accounting, Fiscal Policy, Inflation, RBI Monetary Policy, Banking reforms, and Trade.",
        "topics": ["National Income & GDP Measurement", "Fiscal Deficit & FRBM Architecture", "Monetary Policy Committee & RBI Tools", "Banking System & NPAs", "Foreign Trade & Balance of Payments"]
    },
    "Environment": {
        "id": "Environment",
        "display_name": "Environment & Ecology",
        "icon": "🌿",
        "color": "teal",
        "description": "Ecology principles, Biodiversity conservation, National Parks, Wildlife Protection Act, Climate Change treaties, and Ramsar sites.",
        "topics": ["Ecosystems & Biodiversity Hotspots", "Wildlife Protection Act & Protected Areas", "UNFCCC & Paris Agreement", "Ramsar Wetlands & Montreux Record", "Pollution Control & Renewable Energy"]
    },
    "Science_and_Technology": {
        "id": "Science_and_Technology",
        "display_name": "Science & Technology",
        "icon": "🔬",
        "color": "blue",
        "description": "Biotechnology, CRISPR gene editing, ISRO space missions, Artificial Intelligence, Quantum Computing, and Nanomaterials.",
        "topics": ["Biotechnology & Gene Editing", "ISRO Launch Vehicles & Lunar Missions", "Quantum Computing & National Quantum Mission", "Emerging Tech, AI & 5G/6G Networks", "Nanotechnology & Advanced Materials"]
    },
    "Art_and_Culture": {
        "id": "Art_and_Culture",
        "display_name": "Indian Art & Culture",
        "icon": "🎨",
        "color": "purple",
        "description": "Nagara/Dravida architecture, Rock-cut caves of Ajanta & Ellora, Classical dances, Classical music, and Miniature paintings.",
        "topics": ["Nagara, Dravida & Vesara Temple Architecture", "Ajanta, Ellora & Rock-Cut Caves", "Classical Dance Traditions of India", "Miniature Painting Schools", "UNESCO Tangible & Intangible Heritage"]
    },
    "Ethics": {
        "id": "Ethics",
        "display_name": "Ethics, Integrity & Aptitude",
        "icon": "🧭",
        "color": "rose",
        "description": "Ethics & Human Interface, Moral Thinkers, Emotional Intelligence, Nolan Principles of Public Life, and Probity in Governance.",
        "topics": ["Essence & Determinants of Ethics", "Utilitarianism vs Deontological Morality", "Emotional Intelligence in Civil Administration", "Nolan Principles & Conflict of Interest", "Probity in Governance & Whistleblowing"]
    }
}

# Course-Specific Subject Definitions
STATE_PCS_SUBJECTS = {
    "Indian_Polity": UPSC_SUBJECTS["Indian_Polity"],
    "History": UPSC_SUBJECTS["History"],
    "Geography": UPSC_SUBJECTS["Geography"],
    "Economy": UPSC_SUBJECTS["Economy"],
    "Environment": UPSC_SUBJECTS["Environment"],
    "Science_and_Technology": UPSC_SUBJECTS["Science_and_Technology"],
    "State_GK_Governance": {
        "id": "State_GK_Governance",
        "display_name": "State Specific GK & Administration",
        "icon": "🏛️",
        "color": "purple",
        "description": "State History & Culture, State Geography, Welfare Schemes, State Budget, and Panchayati Raj.",
        "topics": ["State History & Heritage", "State Geography & Natural Resources", "State Government Schemes & Budget", "Panchayati Raj & Local Administration", "State Current Affairs"]
    },
    "CSAT_Aptitude": {
        "id": "CSAT_Aptitude",
        "display_name": "CSAT & General Mental Ability",
        "icon": "🧠",
        "color": "rose",
        "description": "Comprehension, Logical Reasoning, Analytical Ability, Basic Numeracy, and Data Interpretation.",
        "topics": ["Reading Comprehension", "Logical Reasoning & Analytical Ability", "Basic Numeracy & Quantitative Skills", "Data Interpretation", "Decision Making & Problem Solving"]
    }
}

SSC_SUBJECTS = {
    "Quantitative_Aptitude": {
        "id": "Quantitative_Aptitude",
        "display_name": "Quantitative Aptitude",
        "icon": "➗",
        "color": "indigo",
        "description": "Number System, Percentage, Profit & Loss, Ratio, Algebra, Geometry, Trigonometry, and Data Interpretation.",
        "topics": ["Number System & Simplification", "Percentage, Profit & Loss", "Time, Speed, Distance & Work", "Algebra & Trigonometry", "Geometry & Mensuration", "Data Interpretation"]
    },
    "General_Intelligence_Reasoning": {
        "id": "General_Intelligence_Reasoning",
        "display_name": "General Intelligence & Reasoning",
        "icon": "🧩",
        "color": "amber",
        "description": "Verbal & Non-Verbal Reasoning, Analogy, Coding-Decoding, Series, Syllogism, and Spatial Visualization.",
        "topics": ["Analogy & Classification", "Coding-Decoding & Number Series", "Syllogism & Venn Diagrams", "Blood Relations & Direction Sense", "Non-Verbal & Spatial Reasoning"]
    },
    "English_Comprehension": {
        "id": "English_Comprehension",
        "display_name": "English Comprehension",
        "icon": "📖",
        "color": "cyan",
        "description": "Grammar, Error Spotting, Cloze Test, Reading Comprehension, Synonyms/Antonyms, Idioms, and Voice/Narration.",
        "topics": ["Reading Comprehension & Cloze Test", "Error Spotting & Sentence Improvement", "Synonyms, Antonyms & Idioms", "Active-Passive & Direct-Indirect", "Para Jumbles & One-Word Substitution"]
    },
    "SSC_General_Awareness": {
        "id": "SSC_General_Awareness",
        "display_name": "General Awareness & Static GK",
        "icon": "🌐",
        "color": "emerald",
        "description": "Indian History, Polity, Geography, Economy, General Science, Static GK, and Current Affairs for SSC.",
        "topics": ["Indian History & Polity Basics", "Geography & Economy Overview", "Everyday Science & Computers", "Awards, Sports & Books", "Current National & International Affairs"]
    }
}

BANKING_SUBJECTS = {
    "Banking_Quantitative_Aptitude": {
        "id": "Banking_Quantitative_Aptitude",
        "display_name": "Quantitative Aptitude & DI",
        "icon": "📊",
        "color": "indigo",
        "description": "Data Interpretation, Caselets, Quadratic Equations, Number Series, Arithmetic, and Data Sufficiency.",
        "topics": ["Data Interpretation & Caselets", "Quadratic Equations & Number Series", "Arithmetic Word Problems", "Approximation & Simplification", "Data Sufficiency"]
    },
    "Banking_Reasoning_Ability": {
        "id": "Banking_Reasoning_Ability",
        "display_name": "Reasoning & Computer Aptitude",
        "icon": "🧠",
        "color": "purple",
        "description": "Seating Arrangement, Puzzles, Inequalities, Syllogism, Machine Input-Output, and Computer Fundamentals.",
        "topics": ["Seating Arrangement & Puzzles", "Inequalities & Syllogism", "Input-Output & Coding-Decoding", "Critical & Logical Reasoning", "Computer Fundamentals & Networking"]
    },
    "Banking_English_Language": {
        "id": "Banking_English_Language",
        "display_name": "English Language",
        "icon": "✍️",
        "color": "cyan",
        "description": "Reading Comprehension, Cloze Test, Error Detection, Phrase Replacement, and Para Jumbles.",
        "topics": ["Reading Comprehension", "Cloze Test & Double Fillers", "Error Detection & Phrase Replacement", "Para Jumbles & Sentence Connectors", "Vocabulary & Word Usage"]
    },
    "Banking_Financial_Awareness": {
        "id": "Banking_Financial_Awareness",
        "display_name": "Banking & Financial Awareness",
        "icon": "🏦",
        "color": "emerald",
        "description": "RBI Monetary Policy, Banking Regulations, NPAs, Capital Markets, Digital Payments, and Union Budget.",
        "topics": ["RBI Structure & Monetary Policy", "Banking Regulations & NPAs", "Financial Markets & Capital Instruments", "Government Schemes & Union Budget", "Digital Banking & Payment Systems"]
    },
    "Economic_Social_Issues": {
        "id": "Economic_Social_Issues",
        "display_name": "Economic & Social Issues (RBI)",
        "icon": "📈",
        "color": "teal",
        "description": "Growth & Development, Economic Reforms, Poverty & Employment, Social Infrastructure, and Global Institutions.",
        "topics": ["Growth, Development & Sustainable Goals", "Indian Economy & Structural Reforms", "Poverty Alleviation & Employment", "Social Infrastructure & Demographics", "International Economic Institutions"]
    }
}

# Scalable Multi-Exam Series Registry
EXAM_SERIES_REGISTRY = {
    "UPSC": {
        "id": "UPSC",
        "short_name": "UPSC",
        "name": "UPSC Civil Services",
        "full_name": "UPSC Civil Services Examination (CSE)",
        "tagline": "Prelims Paper-I General Studies",
        "icon": "🇮🇳",
        "marking_scheme": "UPSC Prelims Marking (+2.00 / -0.66)",
        "marks_per_correct": 2.0,
        "negative_penalty": 0.66,
        "subjects": UPSC_SUBJECTS
    },
    "State_PCS": {
        "id": "State_PCS",
        "short_name": "State PCS",
        "name": "State PCS Exams",
        "full_name": "State Public Service Commission (State PCS / Combined Administrative Exam)",
        "tagline": "General Studies & State Administration Paper-I",
        "icon": "🏛️",
        "marking_scheme": "State PCS Marking (+2.00 / -0.66)",
        "marks_per_correct": 2.0,
        "negative_penalty": 0.66,
        "subjects": STATE_PCS_SUBJECTS
    },
    "SSC": {
        "id": "SSC",
        "short_name": "SSC CGL",
        "name": "SSC CGL / CHSL",
        "full_name": "Staff Selection Commission (SSC CGL / CHSL)",
        "tagline": "Tier-I General Awareness & Studies",
        "icon": "📋",
        "marking_scheme": "SSC CGL Marking (+2.00 / -0.50)",
        "marks_per_correct": 2.0,
        "negative_penalty": 0.50,
        "subjects": SSC_SUBJECTS
    },
    "Banking": {
        "id": "Banking",
        "short_name": "Banking & RBI",
        "name": "Banking & RBI Grade B",
        "full_name": "Banking & RBI Grade B Examinations",
        "tagline": "Economic, Social Issues & General Financial Awareness",
        "icon": "🏦",
        "marking_scheme": "Banking Marking (+1.00 / -0.25)",
        "marks_per_correct": 1.0,
        "negative_penalty": 0.25,
        "subjects": BANKING_SUBJECTS
    }
}


@dataclass
class SourceReference:
    document: str
    page: int
    relevance_score: Optional[float] = None

    def to_dict(self):
        return asdict(self)


@dataclass
class MCQQuestion:
    question_id: str
    question: str
    options: Dict[str, str]  # {"A": ..., "B": ..., "C": ..., "D": ...}
    correct_answer: str      # "A", "B", "C", or "D"
    explanation: str
    topic: str
    difficulty: str          # "Easy", "Medium", "Hard"
    source_references: List[Dict[str, Any]] = field(default_factory=list)
    pyq_pattern_used: str = "UPSC Statement Based"
    subject: Optional[str] = None
    subject_name: Optional[str] = None

    def to_dict(self, include_answer: bool = True) -> Dict[str, Any]:
        data = {
            "question_id": self.question_id,
            "question": self.question,
            "options": self.options,
            "topic": self.topic,
            "difficulty": self.difficulty,
            "pyq_pattern_used": self.pyq_pattern_used,
            "subject": self.subject,
            "subject_name": self.subject_name,
        }
        if include_answer:
            data["correct_answer"] = self.correct_answer
            data["explanation"] = self.explanation
            data["source_references"] = self.source_references
        return data


@dataclass
class TestSession:
    session_id: str
    user_id: str
    exam: str  # "UPSC"
    subject: str
    difficulty: str  # "Easy", "Medium", "Hard", "Mixed"
    total_questions: int
    topic: Optional[str] = None
    topic_order: List[str] = field(default_factory=list)
    questions: List[MCQQuestion] = field(default_factory=list)
    user_answers: Dict[int, str] = field(default_factory=dict)  # {0: "A", 1: "C"}
    status: str = "active"  # "active", "submitted", "abandoned"
    created_at: str = field(default_factory=lambda: datetime.utcnow().isoformat())
    submitted_at: Optional[str] = None
    time_taken_seconds: Optional[int] = None
    evaluation: Optional[Dict[str, Any]] = None
    is_mock_test: bool = False
    duration_minutes: Optional[int] = None
    mock_plan: List[Dict[str, str]] = field(default_factory=list)

    def to_dict(self, include_answers: bool = False) -> Dict[str, Any]:
        return {
            "session_id": self.session_id,
            "user_id": self.user_id,
            "exam": self.exam,
            "subject": self.subject,
            "difficulty": self.difficulty,
            "total_questions": self.total_questions,
            "topic": self.topic,
            "is_mock_test": self.is_mock_test,
            "duration_minutes": self.duration_minutes,
            "questions_count": len(self.questions),
            "questions": [q.to_dict(include_answer=include_answers) for q in self.questions],
            "user_answers": self.user_answers,
            "status": self.status,
            "created_at": self.created_at,
            "submitted_at": self.submitted_at,
            "time_taken_seconds": self.time_taken_seconds,
            "evaluation": self.evaluation,
        }
