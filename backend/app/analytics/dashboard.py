from __future__ import annotations

import logging

import pandas as pd
import streamlit as st
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.db.session import engine
from app.evaluation import evaluate_ranking, score_gap_by_group

logger = logging.getLogger(__name__)


@st.cache_data(ttl=300)
def _load_job_data() -> tuple[pd.DataFrame, pd.DataFrame]:
    with engine.connect() as connection:
        jobs = pd.read_sql_query(
            text(
                """
                SELECT id::text AS job_id, source, title, normalized_title,
                       company_name, location, work_mode, minimum_salary,
                       maximum_salary, salary_currency, salary_period, posted_at
                FROM jobs
                """
            ),
            connection,
        )
        skills = pd.read_sql_query(
            text(
                """
                SELECT js.job_id::text AS job_id, s.canonical_name AS skill
                FROM job_skills AS js
                JOIN skills AS s ON s.id = js.skill_id
                """
            ),
            connection,
        )
    return jobs, skills


def _show_job_eda(jobs: pd.DataFrame, skills: pd.DataFrame) -> None:
    st.subheader("Ingested job listings")
    st.dataframe(
        jobs[["title", "company_name", "location", "work_mode", "source"]].head(100),
        width="stretch",
        hide_index=True,
    )

    title_counts = jobs["normalized_title"].fillna(jobs["title"]).value_counts().head(20)
    st.subheader("Most common job titles")
    st.bar_chart(title_counts)

    left, right = st.columns(2)
    with left:
        st.subheader("Work modes")
        st.bar_chart(jobs["work_mode"].fillna("unspecified").value_counts())
    with right:
        st.subheader("Locations")
        st.bar_chart(jobs["location"].fillna("unspecified").value_counts().head(15))

    st.subheader("Salary spread (not currency-converted)")
    salaries = jobs.loc[
        jobs["minimum_salary"].notna() | jobs["maximum_salary"].notna()
    ].copy()
    if salaries.empty:
        st.info("No salary data is available yet.")
    else:
        salaries["minimum_salary"] = pd.to_numeric(
            salaries["minimum_salary"], errors="coerce"
        )
        salaries["maximum_salary"] = pd.to_numeric(
            salaries["maximum_salary"], errors="coerce"
        )
        salaries["salary_midpoint"] = salaries[
            ["minimum_salary", "maximum_salary"]
        ].mean(axis=1)
        salaries["currency_period"] = (
            salaries["salary_currency"].fillna("unknown")
            + " / "
            + salaries["salary_period"].fillna("unknown")
        )
        st.dataframe(
            salaries.groupby("currency_period")["salary_midpoint"]
            .agg(["count", "median", "min", "max"])
            .reset_index(),
            width="stretch",
            hide_index=True,
        )
        st.bar_chart(
            salaries.groupby("currency_period")["salary_midpoint"].median()
        )

    st.subheader("Skills in demand")
    if skills.empty:
        st.info("No normalized job skills are available yet.")
    else:
        demand = (
            skills.drop_duplicates(["job_id", "skill"])["skill"]
            .value_counts()
            .head(20)
        )
        st.bar_chart(demand)

    st.subheader("Skill-gap exploration by target title")
    target_title = st.text_input("Target title contains")
    current_skills = st.text_input("Your skills (comma separated)")
    if target_title.strip():
        title_mask = jobs["title"].str.contains(
            target_title.strip(),
            case=False,
            regex=False,
            na=False,
        )
        matching_job_ids = set(jobs.loc[title_mask, "job_id"])
        relevant_skills = skills.loc[skills["job_id"].isin(matching_job_ids)]
        if relevant_skills.empty:
            st.info("No tagged jobs match this title filter.")
        else:
            known_skills = {
                skill.strip().casefold()
                for skill in current_skills.split(",")
                if skill.strip()
            }
            gaps = (
                relevant_skills.drop_duplicates(["job_id", "skill"])
                .groupby("skill")["job_id"]
                .nunique()
                .sort_values(ascending=False)
                .rename("jobs_demanding_skill")
                .reset_index()
            )
            gaps["already_listed"] = gaps["skill"].str.casefold().isin(known_skills)
            st.dataframe(
                gaps.loc[~gaps["already_listed"]].head(20),
                width="stretch",
                hide_index=True,
            )
            st.caption(
                "This is a descriptive frequency analysis, not a qualification "
                "or recommendation."
            )


def _show_evaluation() -> None:
    st.subheader("Labeled ranking evaluation")
    st.caption(
        "Upload a local CSV with user_id, job_id, label (0-4), and score. "
        "The uploaded file is evaluated in memory and is not stored by this dashboard."
    )
    uploaded = st.file_uploader("Labeled evaluation CSV", type="csv")
    if uploaded is None:
        return
    try:
        frame = pd.read_csv(uploaded)
        metrics = evaluate_ranking(frame.to_dict(orient="records"), k=10)
    except (UnicodeDecodeError, pd.errors.ParserError, ValueError) as exc:
        st.error(f"Could not evaluate this CSV: {exc}")
        return
    if metrics.ndcg_at_k is None:
        st.warning("No queries with relevant labels were available for evaluation.")
    else:
        left, middle, right = st.columns(3)
        left.metric("NDCG@10", f"{metrics.ndcg_at_k:.3f}")
        middle.metric("Precision@10", f"{metrics.precision_at_k:.3f}")
        right.metric("Recall@10", f"{metrics.recall_at_k:.3f}")
    st.caption(
        f"Evaluated queries: {metrics.evaluated_queries}; "
        f"skipped without relevant jobs: {metrics.skipped_queries}."
    )

    if "audit_group" not in frame.columns:
        st.info("Add an audit_group column to an appropriately consented dataset for a score-gap report.")
        return
    st.warning(
        "Audit groups are used only for aggregate reporting. Do not use group "
        "membership as a model feature or include names, photos, or age proxies."
    )
    try:
        gap = score_gap_by_group(frame.to_dict(orient="records"))
    except ValueError as exc:
        st.error(f"Could not calculate the audit report: {exc}")
        return
    st.write(
        "Maximum difference between group mean user-level scores: "
        + (
            f"{gap.max_mean_score_gap:.3f}"
            if gap.max_mean_score_gap is not None
            else "not available (fewer than two groups)"
        )
    )
    st.dataframe(
        pd.DataFrame(
            [
                {
                    "audit_group": group.group,
                    "mean_user_score": group.mean_score,
                    "users": group.user_count,
                }
                for group in gap.groups
            ]
        ),
        width="stretch",
        hide_index=True,
    )


def main() -> None:
    st.set_page_config(page_title="Seekr Analytics", layout="wide")
    st.title("Seekr job matching analytics")
    st.caption(
        "Internal, descriptive analytics. Job data comes from ingested listings; "
        "user CVs and profile data are not queried."
    )
    if st.sidebar.button("Refresh cached job data"):
        st.cache_data.clear()

    try:
        jobs, skills = _load_job_data()
    except SQLAlchemyError:
        logger.exception("Could not load ingested jobs for the analytics dashboard")
        st.error(
            "Job analytics are unavailable. Check DATABASE_URL and confirm the "
            "database migrations have run."
        )
        st.stop()

    if jobs.empty:
        st.info("No jobs have been ingested yet.")
    else:
        first, second, third = st.columns(3)
        first.metric("Listings", f"{len(jobs):,}")
        second.metric("Sources", str(jobs["source"].nunique()))
        third.metric("Companies", str(jobs["company_name"].nunique()))
        _show_job_eda(jobs, skills)

    st.divider()
    _show_evaluation()


if __name__ == "__main__":
    main()
