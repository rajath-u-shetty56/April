"""Shared fixtures for cross-layer validation tests."""

import pytest
from django.core.management import call_command
from rest_framework.test import APIClient

from analytics_platform.ingestion.credentials import create_credential
from scripts.mock_analytics_dataset import BATCH_SIZE, build_dataset
from tests.support import store_mock_dataset


@pytest.fixture
def ingested_mock_dataset(project):
    """Full synthetic dataset through public capture and bulk ingestion."""
    _, secret = create_credential(project, name="mock-validation-ingest")
    producer = APIClient()
    producer.credentials(HTTP_AUTHORIZATION=f"Bearer {secret}")
    dataset = build_dataset()
    for profile in dataset.profile_events:
        response = producer.post("/api/v1/capture/", profile, format="json")
        assert response.status_code == 201, response.data
    events = dataset.behavioral_events
    for index in range(0, len(events), BATCH_SIZE):
        batch = events[index : index + BATCH_SIZE]
        response = producer.post("/api/v1/bulk/", {"events": batch}, format="json")
        assert response.status_code == 200, response.data
        assert response.data["accepted"] == len(batch)
        assert response.data["rejected"] == 0
    return dataset


@pytest.fixture
def stored_mock_dataset(project):
    """Same dataset written directly, for tests that are not about ingestion."""
    return store_mock_dataset(project)


@pytest.fixture
def contact_center_pm_seeded(project, ingested_mock_dataset):
    """Published Contact Center semantics and pm_overview after mock ingest."""
    call_command("seed_contact_center_reporting", project_id=str(project.pk))
    return ingested_mock_dataset
