import pytest


def test_create_list_get_clients(client):
    assert client.get("/api/clients").json() == []
    response = client.post("/api/clients", json={"nombre": " Cliente sintético "})
    assert response.status_code == 201
    account = response.json()
    assert account["nombre"] == "Cliente sintético"
    assert account["saldo"] == 0
    assert account["created_at"].endswith("Z")
    assert client.get(response.headers["location"]).json() == account
    assert client.get("/api/clients").json() == [account]
    assert client.get("/api/clients/999999").status_code == 404


@pytest.mark.parametrize(
    "payload", [{}, {"nombre": " "}, {"nombre": 1}, {"nombre": "x", "id": 7}, None]
)
def test_invalid_clients_leave_no_rows(client, payload):
    assert client.post("/api/clients", json=payload).status_code == 400
    assert client.get("/api/clients").json() == []


def test_http_boundaries(client):
    assert client.post("/api/clients", content='{"nombre":"x"}').status_code == 400
    assert client.get("/api/clients/nope").status_code == 400
    assert client.delete("/api/clients").status_code == 405
    assert client.get("/api/clients", headers={"Host": "evil.invalid"}).status_code == 403
    assert (
        client.post(
            "/api/clients", json={"nombre": "x"}, headers={"Origin": "https://evil.invalid"}
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/clients", content="x" * 17000, headers={"Content-Type": "application/json"}
        ).status_code
        == 400
    )


def test_archive_is_reversible_idempotent_and_preserves_history(client):
    database = client.app.state.database
    account = client.post("/api/clients", json={"nombre": "Cuenta sintetica"}).json()
    other = client.post("/api/clients", json={"nombre": "Otra cuenta"}).json()
    cid = account["id"]
    with database.transaction() as connection:
        connection.execute(
            "INSERT INTO movements(client_id,origin,kind,description,debit,credit,balance) "
            "VALUES (?,'imported','historical','Ejemplo',0,0,17)",
            (cid,),
        )
    history = client.get(f"/api/clients/{cid}/movements").json()
    for archived in [True, True, False, False]:
        response = client.put(f"/api/clients/{cid}/archive", json={"archived": archived})
        assert response.status_code == 200
        assert response.json()["archived"] is archived
        assert response.json()["saldo"] == 17
        assert client.get(f"/api/clients/{cid}/movements").json() == history
        assert client.get(f"/api/clients/{other['id']}").json() == other
    assert client.put("/api/clients/999999/archive", json={"archived": True}).status_code == 404
    for value in ["true", 1, None]:
        assert (
            client.put(f"/api/clients/{cid}/archive", json={"archived": value}).status_code == 400
        )
    assert (
        client.put(
            f"/api/clients/{cid}/archive",
            json={"archived": True},
            headers={"Origin": "https://evil.invalid"},
        ).status_code
        == 403
    )
