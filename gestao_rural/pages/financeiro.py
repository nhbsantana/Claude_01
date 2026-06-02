from typing import List
from sqlmodel import select
from pydantic import BaseModel
import reflex as rx
from gestao_rural.auth import AuthState
from gestao_rural.models import Contabil, Financeiro
from gestao_rural.components.layout import page_layout
from gestao_rural.extrato_parser import TransacaoImport, parse_extrato_caixa


class FinanceiroRecord(BaseModel):
    id: int = 0
    data: str = ""
    banco_origem: str = ""
    conta: str = ""
    valor_extrato: float = 0.0
    valor_sitio: float = 0.0
    observacao: str = ""
    modalidade: str = ""
    recebedor: str = ""
    ids_contabil: List[int] = []


class ContabilOption(BaseModel):
    id: int = 0
    label: str = ""


class FinanceiroState(AuthState):
    records: List[FinanceiroRecord] = []
    contabil_options: List[ContabilOption] = []

    dialog_open: bool = False
    editing_id: int = 0

    f_data: str = ""
    f_banco_origem: str = ""
    f_conta: str = ""
    f_valor_extrato: str = "0"
    f_valor_sitio: str = "0"
    f_observacao: str = ""
    f_modalidade: str = ""
    f_recebedor: str = ""
    f_ids_contabil: List[int] = []

    # --- Filtros ---
    filtro_data_inicio: str = ""
    filtro_data_fim: str = ""
    filtro_recebedor: str = ""
    filtro_valor_min: str = ""
    filtro_valor_max: str = ""

    total_geral: float = 0.0
    total_mes: float = 0.0
    total_ano: float = 0.0

    @rx.var
    def total_geral_fmt(self) -> str:
        return f"R$ {self.total_geral:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")

    @rx.var
    def total_mes_fmt(self) -> str:
        return f"R$ {self.total_mes:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")

    @rx.var
    def total_ano_fmt(self) -> str:
        return f"R$ {self.total_ano:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")

    # --- Importação de extrato ---
    import_dialog_open: bool = False
    import_step: str = "upload"   # "upload" | "loading" | "preview"
    import_transacoes: List[TransacaoImport] = []
    import_conta: str = ""
    import_error: str = ""

    def on_page_load(self):
        if not self.is_logged_in:
            return rx.redirect("/login")
        self._load_contabil_options()
        self._load_records()

    def _load_contabil_options(self):
        with rx.session() as session:
            rows = session.exec(select(Contabil).order_by(Contabil.data.desc())).all()
            self.contabil_options = [
                ContabilOption(
                    id=r.id_contabil or 0,
                    label=f"#{r.id_contabil} — {r.fornecedor} R${r.valor:.2f} ({r.data})",
                )
                for r in rows
            ]

    def _load_records(self):
        import datetime
        hoje = datetime.date.today()
        mes_atual = hoje.strftime("%Y-%m")
        ano_atual = hoje.strftime("%Y")

        with rx.session() as session:
            all_rows = session.exec(select(Financeiro)).all()
            self.total_geral = sum(r.valor_sitio for r in all_rows)
            self.total_mes = sum(r.valor_sitio for r in all_rows if r.data.startswith(mes_atual))
            self.total_ano = sum(r.valor_sitio for r in all_rows if r.data.startswith(ano_atual))

            query = select(Financeiro)
            if self.filtro_data_inicio:
                query = query.where(Financeiro.data >= self.filtro_data_inicio)
            if self.filtro_data_fim:
                query = query.where(Financeiro.data <= self.filtro_data_fim)
            if self.filtro_recebedor:
                query = query.where(
                    Financeiro.recebedor.ilike(f"%{self.filtro_recebedor}%")
                )
            if self.filtro_valor_min:
                try:
                    query = query.where(
                        Financeiro.valor_sitio >= float(self.filtro_valor_min.replace(",", "."))
                    )
                except ValueError:
                    pass
            if self.filtro_valor_max:
                try:
                    query = query.where(
                        Financeiro.valor_sitio <= float(self.filtro_valor_max.replace(",", "."))
                    )
                except ValueError:
                    pass
            query = query.order_by(Financeiro.data.asc(), Financeiro.id_financeiro.asc())
            rows = session.exec(query).all()
            self.records = [
                FinanceiroRecord(
                    id=r.id_financeiro or 0,
                    data=r.data,
                    banco_origem=r.banco_origem,
                    conta=r.conta,
                    valor_extrato=r.valor_extrato,
                    valor_sitio=r.valor_sitio,
                    observacao=r.observacao,
                    modalidade=r.modalidade,
                    recebedor=r.recebedor,
                    ids_contabil=r.ids_contabil or [],
                )
                for r in rows
            ]

    def _sync_contabil_links(self, financeiro_id: int, ids_contabil: List[int], session):
        all_contabil = session.exec(select(Contabil)).all()
        for c in all_contabil:
            ids = list(c.ids_financeiro or [])
            if c.id_contabil in ids_contabil:
                if financeiro_id not in ids:
                    ids.append(financeiro_id)
                    c.ids_financeiro = ids
                    session.add(c)
            else:
                if financeiro_id in ids:
                    ids.remove(financeiro_id)
                    c.ids_financeiro = ids
                    session.add(c)

        for c in all_contabil:
            if c.id_contabil in ids_contabil:
                fins = session.exec(
                    select(Financeiro).where(
                        Financeiro.id_financeiro.in_(c.ids_financeiro or [])
                    )
                ).all()
                c.quitado = sum(f.valor_sitio for f in fins) >= c.valor
                session.add(c)

    def open_new(self):
        import datetime
        self.editing_id = 0
        self.f_data = datetime.date.today().isoformat()
        self.f_banco_origem = ""
        self.f_conta = ""
        self.f_valor_extrato = "0"
        self.f_valor_sitio = "0"
        self.f_observacao = ""
        self.f_modalidade = ""
        self.f_recebedor = ""
        self.f_ids_contabil = []
        self.dialog_open = True

    def open_edit(self, rec: FinanceiroRecord):
        self.editing_id = rec.id
        self.f_data = rec.data
        self.f_banco_origem = rec.banco_origem
        self.f_conta = rec.conta
        self.f_valor_extrato = str(rec.valor_extrato)
        self.f_valor_sitio = str(rec.valor_sitio)
        self.f_observacao = rec.observacao
        self.f_modalidade = rec.modalidade
        self.f_recebedor = rec.recebedor
        self.f_ids_contabil = list(rec.ids_contabil)
        self.dialog_open = True

    def close_dialog(self):
        self.dialog_open = False

    def set_dialog_open(self, v: bool):
        self.dialog_open = v

    def set_f_data(self, v: str):
        self.f_data = v

    def set_f_banco_origem(self, v: str):
        self.f_banco_origem = v

    def set_f_conta(self, v: str):
        self.f_conta = v

    def set_f_valor_extrato(self, v: str):
        self.f_valor_extrato = v

    def set_f_valor_sitio(self, v: str):
        self.f_valor_sitio = v

    def set_f_observacao(self, v: str):
        self.f_observacao = v

    def set_f_modalidade(self, v: str):
        self.f_modalidade = v

    def set_f_recebedor(self, v: str):
        self.f_recebedor = v

    def toggle_contabil(self, c_id: int):
        if c_id in self.f_ids_contabil:
            self.f_ids_contabil = [x for x in self.f_ids_contabil if x != c_id]
        else:
            self.f_ids_contabil = [*self.f_ids_contabil, c_id]

    # --- Métodos de importação de extrato ---

    def set_import_dialog_open(self, v: bool):
        self.import_dialog_open = v
        if not v:
            self.import_step = "upload"
            self.import_transacoes = []
            self.import_error = ""

    # Setters dos filtros
    def set_filtro_data_inicio(self, v: str):
        self.filtro_data_inicio = v

    def set_filtro_data_fim(self, v: str):
        self.filtro_data_fim = v

    def set_filtro_recebedor(self, v: str):
        self.filtro_recebedor = v

    def set_filtro_valor_min(self, v: str):
        self.filtro_valor_min = v

    def set_filtro_valor_max(self, v: str):
        self.filtro_valor_max = v

    def aplicar_filtros(self):
        self._load_records()

    def limpar_filtros(self):
        self.filtro_data_inicio = ""
        self.filtro_data_fim = ""
        self.filtro_recebedor = ""
        self.filtro_valor_min = ""
        self.filtro_valor_max = ""
        self._load_records()

    def set_import_conta(self, v: str):
        self.import_conta = v

    def set_import_step(self, v: str):
        self.import_step = v

    def open_import(self):
        self.import_step = "upload"
        self.import_transacoes = []
        self.import_error = ""
        self.import_conta = ""
        self.import_dialog_open = True

    async def handle_upload(self, files: list[rx.UploadFile]):
        if not files:
            return
        self.import_step = "loading"
        yield
        try:
            data = await files[0].read()
            conta, transacoes = parse_extrato_caixa(data)
            self.import_conta = conta
            self.import_transacoes = transacoes
            self.import_step = "preview"
        except Exception as e:
            self.import_error = str(e)
            self.import_step = "upload"

    def toggle_transacao(self, idx: int):
        for item in self.import_transacoes:
            if item.idx == idx:
                item.selecionado = not item.selecionado
        self.import_transacoes = list(self.import_transacoes)

    def selecionar_todos(self):
        for item in self.import_transacoes:
            item.selecionado = True
        self.import_transacoes = list(self.import_transacoes)

    def desselecionar_todos(self):
        for item in self.import_transacoes:
            item.selecionado = False
        self.import_transacoes = list(self.import_transacoes)

    def toggle_todas(self):
        todas = all(t.selecionado for t in self.import_transacoes)
        for item in self.import_transacoes:
            item.selecionado = not todas
        self.import_transacoes = list(self.import_transacoes)

    @rx.var
    def todas_selecionadas(self) -> bool:
        return bool(self.import_transacoes) and all(
            t.selecionado for t in self.import_transacoes
        )

    def confirmar_importacao(self):
        with rx.session() as session:
            for t in self.import_transacoes:
                if t.selecionado:
                    session.add(Financeiro(
                        data=t.data,
                        banco_origem="Caixa Econômica Federal",
                        conta=self.import_conta,
                        valor_extrato=t.valor,
                        valor_sitio=t.valor,
                        observacao="",
                        modalidade=t.modalidade,
                        recebedor=t.recebedor,
                        ids_contabil=[],
                    ))
            session.commit()
        self.import_dialog_open = False
        self.import_transacoes = []
        self._load_records()

    def save(self):
        try:
            valor_extrato = float(self.f_valor_extrato.replace(",", "."))
            valor_sitio = float(self.f_valor_sitio.replace(",", "."))
        except ValueError:
            return

        with rx.session() as session:
            if self.editing_id:
                rec = session.get(Financeiro, self.editing_id)
                if rec:
                    rec.data = self.f_data
                    rec.banco_origem = self.f_banco_origem
                    rec.conta = self.f_conta
                    rec.valor_extrato = valor_extrato
                    rec.valor_sitio = valor_sitio
                    rec.observacao = self.f_observacao
                    rec.modalidade = self.f_modalidade
                    rec.recebedor = self.f_recebedor
                    rec.ids_contabil = list(self.f_ids_contabil)
                    session.add(rec)
                    session.commit()
                    self._sync_contabil_links(self.editing_id, list(self.f_ids_contabil), session)
                    session.commit()
            else:
                rec = Financeiro(
                    data=self.f_data,
                    banco_origem=self.f_banco_origem,
                    conta=self.f_conta,
                    valor_extrato=valor_extrato,
                    valor_sitio=valor_sitio,
                    observacao=self.f_observacao,
                    modalidade=self.f_modalidade,
                    recebedor=self.f_recebedor,
                    ids_contabil=list(self.f_ids_contabil),
                )
                session.add(rec)
                session.commit()
                session.refresh(rec)
                if rec.id_financeiro:
                    self._sync_contabil_links(rec.id_financeiro, list(self.f_ids_contabil), session)
                    session.commit()

        self.dialog_open = False
        self._load_records()

    def delete(self, rec_id: int):
        with rx.session() as session:
            rec = session.get(Financeiro, rec_id)
            if rec:
                self._sync_contabil_links(rec_id, [], session)
                session.commit()
                session.delete(rec)
                session.commit()
        self._load_records()


def _form_field(label: str, component: rx.Component) -> rx.Component:
    return rx.box(
        rx.text(label, size="1", font_weight="500", color="#1e293b", margin_bottom="4px"),
        component,
        width="100%",
    )


def _financeiro_form() -> rx.Component:
    return rx.vstack(
        rx.grid(
            _form_field(
                "Data",
                rx.input(
                    type="date",
                    value=FinanceiroState.f_data,
                    on_change=FinanceiroState.set_f_data,
                    width="100%",
                ),
            ),
            _form_field(
                "Banco de Origem",
                rx.input(
                    placeholder="Ex: Caixa, Bradesco",
                    value=FinanceiroState.f_banco_origem,
                    on_change=FinanceiroState.set_f_banco_origem,
                    width="100%",
                ),
            ),
            columns="2",
            spacing="3",
            width="100%",
        ),
        rx.grid(
            _form_field(
                "Conta",
                rx.input(
                    placeholder="Número da conta",
                    value=FinanceiroState.f_conta,
                    on_change=FinanceiroState.set_f_conta,
                    width="100%",
                ),
            ),
            columns="2",
            spacing="3",
            width="100%",
        ),
        rx.grid(
            _form_field(
                "Valor da Transação no Extrato (R$)",
                rx.input(
                    placeholder="0.00",
                    value=FinanceiroState.f_valor_extrato,
                    on_change=FinanceiroState.set_f_valor_extrato,
                    width="100%",
                ),
            ),
            _form_field(
                "Valor Conta Sítio (R$)",
                rx.input(
                    placeholder="0.00",
                    value=FinanceiroState.f_valor_sitio,
                    on_change=FinanceiroState.set_f_valor_sitio,
                    width="100%",
                ),
            ),
            columns="2",
            spacing="3",
            width="100%",
        ),
        rx.grid(
            _form_field(
                "Modalidade",
                rx.select(
                    ["Pix", "Pagamento", "Transferência", "Boleto", "Cartão"],
                    value=FinanceiroState.f_modalidade,
                    on_change=FinanceiroState.set_f_modalidade,
                    placeholder="Selecionar...",
                    width="100%",
                ),
            ),
            _form_field(
                "Recebedor",
                rx.input(
                    placeholder="Nome do recebedor",
                    value=FinanceiroState.f_recebedor,
                    on_change=FinanceiroState.set_f_recebedor,
                    width="100%",
                ),
            ),
            columns="2",
            spacing="3",
            width="100%",
        ),
        _form_field(
            "Observação",
            rx.text_area(
                placeholder="Observações sobre este pagamento...",
                value=FinanceiroState.f_observacao,
                on_change=FinanceiroState.set_f_observacao,
                width="100%",
                rows="2",
            ),
        ),
        rx.cond(
            FinanceiroState.contabil_options.length() > 0,
            rx.box(
                rx.text(
                    "Vincular a Registros Contábeis",
                    size="1",
                    font_weight="500",
                    color="#1e293b",
                    margin_bottom="6px",
                ),
                rx.vstack(
                    rx.foreach(
                        FinanceiroState.contabil_options,
                        lambda opt: rx.hstack(
                            rx.checkbox(
                                checked=FinanceiroState.f_ids_contabil.contains(opt.id),
                                on_change=lambda _: FinanceiroState.toggle_contabil(opt.id),
                            ),
                            rx.text(opt.label, size="1"),
                            spacing="2",
                            align="center",
                        ),
                    ),
                    spacing="1",
                    max_height="150px",
                    overflow_y="auto",
                    padding="0.5em",
                    border="1px solid #e2e8f0",
                    border_radius="6px",
                ),
                width="100%",
            ),
            rx.box(),
        ),
        spacing="3",
        width="100%",
    )


def _table_row(rec: FinanceiroRecord) -> rx.Component:
    return rx.table.row(
        rx.table.cell(rx.text(rec.data, size="2", white_space="nowrap")),
        rx.table.cell(rec.recebedor),
        rx.table.cell(rx.text(f"R$ {rec.valor_extrato:.2f}", size="2")),
        rx.table.cell(rx.text(f"R$ {rec.valor_sitio:.2f}", size="2", font_weight="500")),
        rx.table.cell(rx.badge(rec.modalidade, variant="soft", size="1")),
        rx.table.cell(rec.observacao),
        rx.table.cell(
            rx.text(
                rec.ids_contabil.length().to_string() + " vínculo(s)",
                size="1",
                color="#475569",
            )
        ),
        rx.table.cell(
            rx.hstack(
                rx.icon_button(
                    rx.icon("pencil", size=14),
                    variant="ghost",
                    color_scheme="blue",
                    size="1",
                    on_click=lambda: FinanceiroState.open_edit(rec),
                ),
                rx.icon_button(
                    rx.icon("trash-2", size=14),
                    variant="ghost",
                    color_scheme="red",
                    size="1",
                    on_click=lambda: FinanceiroState.delete(rec.id),
                ),
                spacing="1",
            )
        ),
    )


def _import_dialog() -> rx.Component:
    return rx.dialog.root(
        rx.dialog.trigger(
            rx.button(
                rx.icon("file-up", size=16),
                "Importar Extrato PDF",
                on_click=FinanceiroState.open_import,
                color_scheme="violet",
                variant="soft",
            ),
        ),
        rx.dialog.content(
            rx.dialog.title("Importar Extrato Bancário"),
            # Step: upload
            rx.cond(
                FinanceiroState.import_step == "upload",
                rx.vstack(
                    rx.cond(
                        FinanceiroState.import_error != "",
                        rx.callout(
                            FinanceiroState.import_error,
                            icon="circle-alert",
                            color="red",
                            variant="soft",
                            width="100%",
                        ),
                        rx.box(),
                    ),
                    rx.upload(
                        rx.vstack(
                            rx.icon("upload", size=36, color="#94a3b8"),
                            rx.text(
                                "Arraste o PDF ou clique para selecionar",
                                size="3",
                                color="#475569",
                            ),
                            rx.text(
                                "Caixa Econômica Federal — Extrato por período",
                                size="1",
                                color="#94a3b8",
                            ),
                            align="center",
                            spacing="2",
                            padding="2em",
                        ),
                        id="extrato_upload",
                        accept={"application/pdf": [".pdf"]},
                        max_files=1,
                        border="2px dashed #e2e8f0",
                        border_radius="8px",
                        width="100%",
                        cursor="pointer",
                        _hover={"border_color": "#94a3b8", "background": "#f8fafc"},
                    ),
                    rx.hstack(
                        rx.spacer(),
                        rx.button(
                            "Cancelar",
                            variant="soft",
                            color_scheme="gray",
                            on_click=FinanceiroState.set_import_dialog_open(False),
                        ),
                        rx.button(
                            rx.icon("scan", size=14),
                            "Processar PDF",
                            color_scheme="violet",
                            on_click=FinanceiroState.handle_upload(
                                rx.upload_files(upload_id="extrato_upload")
                            ),
                        ),
                        spacing="2",
                        margin_top="1em",
                        width="100%",
                    ),
                    spacing="3",
                    width="100%",
                ),
            ),
            # Step: loading
            rx.cond(
                FinanceiroState.import_step == "loading",
                rx.vstack(
                    rx.spinner(size="3"),
                    rx.text(
                        "Processando o extrato com IA...",
                        size="3",
                        color="#475569",
                    ),
                    align="center",
                    padding="3em",
                    spacing="3",
                ),
            ),
            # Step: preview
            rx.cond(
                FinanceiroState.import_step == "preview",
                rx.vstack(
                    rx.hstack(
                        rx.vstack(
                            rx.text(
                                FinanceiroState.import_transacoes.length().to_string()
                                + " lançamentos encontrados",
                                size="2",
                                font_weight="500",
                                color="#1e293b",
                            ),
                            rx.box(
                                rx.text("Conta:", size="1", color="#64748b"),
                                rx.input(
                                    value=FinanceiroState.import_conta,
                                    on_change=FinanceiroState.set_import_conta,
                                    placeholder="Número da conta",
                                    size="1",
                                    width="180px",
                                ),
                                display="flex",
                                gap="0.5em",
                                align_items="center",
                            ),
                            spacing="1",
                        ),
                        rx.spacer(),
                        width="100%",
                        align="center",
                    ),
                    rx.box(
                        rx.table.root(
                            rx.table.header(
                                rx.table.row(
                                    rx.table.column_header_cell(
                                        rx.checkbox(
                                            checked=FinanceiroState.todas_selecionadas,
                                            on_change=lambda _: FinanceiroState.toggle_todas(),
                                        ),
                                        color="#334155",
                                    ),
                                    rx.table.column_header_cell("Data", color="#334155"),
                                    rx.table.column_header_cell("Tipo", color="#334155"),
                                    rx.table.column_header_cell("Recebedor", color="#334155"),
                                    rx.table.column_header_cell("Valor", color="#334155"),
                                    rx.table.column_header_cell("Modalidade", color="#334155"),
                                )
                            ),
                            rx.table.body(
                                rx.foreach(
                                    FinanceiroState.import_transacoes,
                                    lambda t: rx.table.row(
                                        rx.table.cell(
                                            rx.checkbox(
                                                checked=t.selecionado,
                                                on_change=lambda _: FinanceiroState.toggle_transacao(t.idx),
                                            )
                                        ),
                                        rx.table.cell(rx.text(t.data, size="1")),
                                        rx.table.cell(rx.text(t.historico, size="1", color="#475569")),
                                        rx.table.cell(rx.text(t.recebedor, size="1")),
                                        rx.table.cell(
                                            rx.text(
                                                "R$ " + t.valor.to_string(),
                                                size="1",
                                                font_weight="500",
                                            )
                                        ),
                                        rx.table.cell(
                                            rx.badge(t.modalidade, variant="soft", size="1")
                                        ),
                                    ),
                                )
                            ),
                            width="100%",
                        ),
                        max_height="380px",
                        overflow_y="auto",
                        border="1px solid #e2e8f0",
                        border_radius="6px",
                        width="100%",
                    ),
                    rx.hstack(
                        rx.spacer(),
                        rx.button(
                            "Voltar",
                            variant="soft",
                            color_scheme="gray",
                            on_click=FinanceiroState.set_import_step("upload"),
                        ),
                        rx.button(
                            rx.icon("download", size=14),
                            "Importar Selecionados",
                            color_scheme="green",
                            on_click=FinanceiroState.confirmar_importacao,
                        ),
                        spacing="2",
                        margin_top="0.75em",
                        width="100%",
                    ),
                    spacing="3",
                    width="100%",
                ),
            ),
            max_width="720px",
        ),
        open=FinanceiroState.import_dialog_open,
        on_open_change=FinanceiroState.set_import_dialog_open,
    )


def _filtros_panel() -> rx.Component:
    return rx.card(
        rx.vstack(
            rx.hstack(
                rx.icon("filter", size=15, color="#475569"),
                rx.text("Filtros", size="2", font_weight="600", color="#1e293b"),
                spacing="2",
                align="center",
            ),
            rx.grid(
                rx.box(
                    rx.text("Data inicial", size="1", color="#475569", margin_bottom="3px"),
                    rx.input(
                        type="date",
                        value=FinanceiroState.filtro_data_inicio,
                        on_change=FinanceiroState.set_filtro_data_inicio,
                        width="100%",
                        size="2",
                    ),
                    width="100%",
                ),
                rx.box(
                    rx.text("Data final", size="1", color="#475569", margin_bottom="3px"),
                    rx.input(
                        type="date",
                        value=FinanceiroState.filtro_data_fim,
                        on_change=FinanceiroState.set_filtro_data_fim,
                        width="100%",
                        size="2",
                    ),
                    width="100%",
                ),
                rx.box(
                    rx.text("Recebedor", size="1", color="#475569", margin_bottom="3px"),
                    rx.input(
                        placeholder="Buscar por nome...",
                        value=FinanceiroState.filtro_recebedor,
                        on_change=FinanceiroState.set_filtro_recebedor,
                        on_key_down=lambda k: rx.cond(
                            k == "Enter", FinanceiroState.aplicar_filtros(), rx.noop()
                        ),
                        width="100%",
                        size="2",
                    ),
                    width="100%",
                ),
                rx.box(
                    rx.text("Valor mínimo (R$)", size="1", color="#475569", margin_bottom="3px"),
                    rx.input(
                        placeholder="0,00",
                        value=FinanceiroState.filtro_valor_min,
                        on_change=FinanceiroState.set_filtro_valor_min,
                        width="100%",
                        size="2",
                    ),
                    width="100%",
                ),
                rx.box(
                    rx.text("Valor máximo (R$)", size="1", color="#475569", margin_bottom="3px"),
                    rx.input(
                        placeholder="0,00",
                        value=FinanceiroState.filtro_valor_max,
                        on_change=FinanceiroState.set_filtro_valor_max,
                        width="100%",
                        size="2",
                    ),
                    width="100%",
                ),
                rx.hstack(
                    rx.button(
                        rx.icon("search", size=14),
                        "Filtrar",
                        on_click=FinanceiroState.aplicar_filtros,
                        color_scheme="blue",
                        size="2",
                        width="100%",
                    ),
                    rx.button(
                        rx.icon("x", size=14),
                        "Limpar",
                        on_click=FinanceiroState.limpar_filtros,
                        variant="soft",
                        color_scheme="gray",
                        size="2",
                        width="100%",
                    ),
                    spacing="2",
                    width="100%",
                    align_self="end",
                    padding_top="1.2em",
                ),
                columns="6",
                spacing="3",
                width="100%",
            ),
            spacing="3",
            width="100%",
        ),
        background="white",
        width="100%",
        padding="1em 1.25em",
    )


def _kpi_card(title: str, value: rx.Var, icon: str, color: str) -> rx.Component:
    return rx.card(
        rx.vstack(
            rx.hstack(
                rx.text(title, size="2", color="#475569"),
                rx.spacer(),
                rx.icon(icon, size=16, color=color),
            ),
            rx.text(value, size="6", font_weight="700", color="#1e293b"),
        ),
        background="white",
        padding="1.25em",
        width="100%",
    )


def financeiro_page() -> rx.Component:
    return page_layout(
        rx.vstack(
            rx.grid(
                _kpi_card("Valor Total (Sítio)", FinanceiroState.total_geral_fmt, "sigma", "#3b82f6"),
                _kpi_card("Total do Mês", FinanceiroState.total_mes_fmt, "calendar", "#16a34a"),
                _kpi_card("Total do Ano", FinanceiroState.total_ano_fmt, "trending-up", "#f59e0b"),
                columns="3",
                spacing="4",
                width="100%",
            ),
            rx.hstack(
                rx.spacer(),
                _import_dialog(),
                rx.dialog.root(
                    rx.dialog.trigger(
                        rx.button(
                            rx.icon("plus", size=16),
                            "Novo Pagamento",
                            on_click=FinanceiroState.open_new,
                            color_scheme="green",
                        ),
                    ),
                    rx.dialog.content(
                        rx.dialog.title("Registro Financeiro"),
                        _financeiro_form(),
                        rx.hstack(
                            rx.spacer(),
                            rx.button(
                                "Cancelar",
                                variant="soft",
                                color_scheme="gray",
                                on_click=FinanceiroState.close_dialog,
                            ),
                            rx.button(
                                "Salvar",
                                on_click=FinanceiroState.save,
                                color_scheme="green",
                            ),
                            spacing="2",
                            margin_top="1em",
                        ),
                        max_width="560px",
                    ),
                    open=FinanceiroState.dialog_open,
                    on_open_change=FinanceiroState.set_dialog_open,
                ),
                width="100%",
                margin_bottom="1em",
            ),
            _filtros_panel(),
            rx.card(
                rx.table.root(
                    rx.table.header(
                        rx.table.row(
                            rx.table.column_header_cell("Data", color="#334155"),
                            rx.table.column_header_cell("Recebedor", color="#334155"),
                            rx.table.column_header_cell("Vl. Extrato", color="#334155"),
                            rx.table.column_header_cell("Vl. Sítio", color="#334155"),
                            rx.table.column_header_cell("Modalidade", color="#334155"),
                            rx.table.column_header_cell("Observação", color="#334155"),
                            rx.table.column_header_cell("Vínculos", color="#334155"),
                            rx.table.column_header_cell(""),
                        )
                    ),
                    rx.table.body(
                        rx.foreach(FinanceiroState.records, _table_row),
                    ),
                    width="100%",
                ),
                width="100%",
                background="white",
                overflow_x="auto",
            ),
            spacing="3",
            width="100%",
        ),
        title="Financeiro",
    )
