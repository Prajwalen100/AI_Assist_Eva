/** The API contracts simple mode uses. Nothing else is reachable from the UI. */

export interface CurrentUser {
  id: string;
  email: string;
  full_name: string;
  role: string;
  college_id: string | null;
  can_publish_results: boolean;
}

export interface CollegeContext {
  id: string;
  name: string;
  code: string;
}

/** A point the model says the answer had to make, and whether it made it. */
export interface GradedPoint {
  point: string;
  credited: boolean;
  /** Verbatim span from the student's answer. Empty if not credited. */
  evidence: string;
}

export type Verdict =
  | "correct"
  | "partial"
  | "incorrect"
  | "unanswered"
  | "pending"
  | "error";

export interface QuestionResult {
  question_id: string;
  question_number: string;
  question_text: string;
  maximum_marks: number;
  answer_id: string | null;
  answer_text: string;
  awarded_marks: number | null;
  verdict: Verdict;
  /** Already chosen to match the language the student wrote in. */
  feedback: string;
  feedback_hindi: string;
  feedback_english: string;
  confidence: number | null;
  needs_teacher_review: boolean;
  review_reason: string;
  amended_by_teacher: boolean;
  points: GradedPoint[];
}

export interface QuickResult {
  examination_id: string;
  answer_sheet_id: string | null;
  title: string;
  created_at: string | null;
  total_awarded: number;
  total_maximum: number;
  percentage: number;
  needs_review: number;
  approved: boolean;
  warnings: string[];
  questions: QuestionResult[];
}

export interface RunSummary {
  examination_id: string;
  answer_sheet_id: string | null;
  title: string;
  created_at: string;
  question_count: number;
  total_awarded: number;
  total_maximum: number;
  needs_review: number;
  approved: boolean;
}

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}

/** One step of a run: where it is, and what it just did. */
export interface RunProgress {
  run_id?: string;
  examination_id?: string;
  phase: "extract" | "grade" | "done";
  label: string;
  completed: number;
  total: number;
  percent: number;
  done: boolean;
  warnings?: string[];
}

/** What the system has learned from this teacher's corrections. */
export interface Calibration {
  corrections: number;
  active: boolean;
  needed: number;
  /** Positive means the AI has been marking more generously than you. */
  bias_per_10: number;
  trend: {
    measurable: boolean;
    corrections: number;
    note: string;
    improved?: boolean;
    error_before_per_10?: number;
    error_now_per_10?: number;
  };
}
