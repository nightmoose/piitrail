from piitrail.project import load_contract, load_project, normalize, pii_kind

from conftest import DEMO


def test_normalize_contract_names():
    assert normalize("Created at") == "created_at"
    assert normalize("Financial Status") == "financial_status"
    assert normalize("email") == "email"


def test_pii_from_format_name_and_hint():
    assert pii_kind("contact", {"format": "email"}) == "email"
    assert pii_kind("firstname", {}) == "name"
    assert pii_kind("last_name", {}) == "name"
    assert pii_kind("mobile_number", {}) == "phone"
    assert pii_kind("body", {"pii": "free_text"}) == "free_text"
    assert pii_kind("email", {"pii": False}) is None
    # A bare "name" is ambiguous (Shopify's "Name" is an order number): not PII by default.
    assert pii_kind("Name", {}) is None
    assert pii_kind("company", {}) is None


def test_demo_contracts_and_overrides():
    project = load_project(DEMO)
    pii = {(s.table, f.column): f.pii for s in project.sources for f in s.fields if f.pii}
    assert pii == {
        ("raw.hubspot_contacts", "email"): "email",
        ("raw.hubspot_contacts", "firstname"): "name",
        ("raw.hubspot_contacts", "lastname"): "name",
        ("raw.hubspot_contacts", "phone"): "phone",
        ("raw.stripe_customers", "email"): "email",
        ("raw.stripe_customers", "name"): "name",       # set by the override in piitrail.yaml
        ("raw.stripe_customers", "phone"): "phone",
        ("raw.shopify_orders", "email"): "email",
        ("raw.support_tickets", "customer_email"): "email",
        ("raw.support_tickets", "body"): "free_text",
    }


def test_contract_field_lines_point_at_the_yaml():
    name, fields = load_contract(DEMO / "contracts" / "hubspot-contacts.yaml")
    assert name == "hubspot-contacts"
    lines = (DEMO / "contracts" / "hubspot-contacts.yaml").read_text().splitlines()
    email = next(f for f in fields if f.column == "email")
    assert "name: email" in lines[email.line - 1]
