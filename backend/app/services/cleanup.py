"""项目与剧集删除的数据库级联和素材文件清理。"""
import logging

from sqlalchemy import or_
from sqlalchemy.orm import Session

from ..models import (Asset, Character, Comment, Episode, Job, Project,
                      ProjectMember, ReviewLink, Script, Shot, ShotReference, ShotSubject, TextAsset)
from .media import asset_path

log = logging.getLogger("dramastudio.cleanup")


def _episode_ids(db: Session, project_id: int) -> list[int]:
    return [row[0] for row in db.query(Episode.id).filter_by(project_id=project_id).all()]


def _shot_ids(db: Session, episode_ids: list[int]) -> list[int]:
    if not episode_ids:
        return []
    return [row[0] for row in db.query(Shot.id).filter(Shot.episode_id.in_(episode_ids)).all()]


def _assets(db: Session, project_id: int | None, episode_ids: list[int],
            shot_ids: list[int]) -> list[Asset]:
    conditions = [Asset.project_id == project_id] if project_id else []
    if episode_ids:
        conditions.append(Asset.episode_id.in_(episode_ids))
    if shot_ids:
        conditions.append(Asset.shot_id.in_(shot_ids))
    return db.query(Asset).filter(or_(*conditions)).all()


def has_active_episode_job(db: Session, episode_id: int) -> bool:
    shot_ids = set(_shot_ids(db, [episode_id]))
    jobs = db.query(Job).filter(Job.status.in_(("pending", "running"))).all()
    return any((job.payload or {}).get("episode_id") == episode_id
               or (job.payload or {}).get("shot_id") in shot_ids for job in jobs)


def has_active_project_job(db: Session, project_id: int) -> bool:
    episode_ids = set(_episode_ids(db, project_id))
    shot_ids = set(_shot_ids(db, list(episode_ids)))
    character_ids = {row[0] for row in db.query(Character.id).filter_by(project_id=project_id).all()}
    jobs = db.query(Job).filter(Job.status.in_(("pending", "running"))).all()
    for job in jobs:
        payload = job.payload or {}
        if (payload.get("project_id") == project_id
                or payload.get("episode_id") in episode_ids
                or payload.get("shot_id") in shot_ids
                or payload.get("character_id") in character_ids):
            return True
    return False


def delete_episode(db: Session, episode: Episode) -> list[str]:
    shot_ids = _shot_ids(db, [episode.id])
    assets = _assets(db, None, [episode.id], shot_ids)
    paths = [asset.path for asset in assets]
    if shot_ids:
        db.query(Comment).filter(Comment.shot_id.in_(shot_ids)).delete(synchronize_session=False)
        db.query(ShotReference).filter(ShotReference.shot_id.in_(shot_ids)).delete(synchronize_session=False)
        db.query(ShotSubject).filter(ShotSubject.shot_id.in_(shot_ids)).delete(synchronize_session=False)
        db.query(Shot).filter(Shot.id.in_(shot_ids)).delete(synchronize_session=False)
    for asset in assets:
        db.delete(asset)
    db.query(Script).filter_by(episode_id=episode.id).delete(synchronize_session=False)
    db.query(TextAsset).filter_by(episode_id=episode.id).delete(synchronize_session=False)
    db.delete(episode)
    return paths


def delete_project(db: Session, project: Project) -> list[str]:
    episode_ids = _episode_ids(db, project.id)
    shot_ids = _shot_ids(db, episode_ids)
    assets = _assets(db, project.id, episode_ids, shot_ids)
    paths = [asset.path for asset in assets]
    if shot_ids:
        db.query(Comment).filter(Comment.shot_id.in_(shot_ids)).delete(synchronize_session=False)
        db.query(ShotReference).filter(ShotReference.shot_id.in_(shot_ids)).delete(synchronize_session=False)
        db.query(ShotSubject).filter(ShotSubject.shot_id.in_(shot_ids)).delete(synchronize_session=False)
        db.query(Shot).filter(Shot.id.in_(shot_ids)).delete(synchronize_session=False)
    db.query(Character).filter_by(project_id=project.id).delete(synchronize_session=False)
    for asset in assets:
        db.delete(asset)
    if episode_ids:
        db.query(Script).filter(Script.episode_id.in_(episode_ids)).delete(synchronize_session=False)
        db.query(Episode).filter(Episode.id.in_(episode_ids)).delete(synchronize_session=False)
    db.query(TextAsset).filter(TextAsset.project_id == project.id).delete(synchronize_session=False)
    if episode_ids:
        db.query(ReviewLink).filter(ReviewLink.episode_id.in_(episode_ids)).delete(synchronize_session=False)
    db.query(ProjectMember).filter_by(project_id=project.id).delete(synchronize_session=False)
    db.delete(project)
    return paths


def remove_files(db: Session, paths: list[str]) -> None:
    """数据库提交后删除实体文件；历史同名路径仍被其他素材引用时保留。"""
    candidates = set(paths)
    remaining = {row[0] for row in db.query(Asset.path).filter(Asset.path.in_(candidates or {""})).all()}
    for relative in candidates - remaining:
        try:
            asset_path(relative).unlink(missing_ok=True)
        except (OSError, ValueError):
            log.warning("failed to remove asset file %s", relative, exc_info=True)
