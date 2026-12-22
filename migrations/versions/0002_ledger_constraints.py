"""Deferred ledger balance and account scope invariants."""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
    CREATE FUNCTION kc_check_posting_scope() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      IF NOT EXISTS (SELECT 1 FROM accounts a JOIN transactions t ON t.book_id = a.book_id
                     WHERE a.id = NEW.account_id AND t.id = NEW.transaction_id AND a.currency = NEW.currency)
      THEN RAISE EXCEPTION 'posting account scope or currency mismatch'; END IF;
      RETURN NEW;
    END $$;
    CREATE TRIGGER posting_scope BEFORE INSERT OR UPDATE ON postings
      FOR EACH ROW EXECUTE FUNCTION kc_check_posting_scope();
    CREATE FUNCTION kc_check_balance() RETURNS trigger LANGUAGE plpgsql AS $$
    DECLARE tx varchar; state varchar;
    BEGIN
      IF TG_TABLE_NAME = 'transactions' THEN tx := COALESCE(NEW.id, OLD.id);
      ELSE tx := COALESCE(NEW.transaction_id, OLD.transaction_id); END IF;
      SELECT status INTO state FROM transactions WHERE id = tx;
      IF state IN ('posted','reversed') THEN
        IF (SELECT count(*) FROM postings WHERE transaction_id = tx) < 2
          OR EXISTS (SELECT currency FROM postings WHERE transaction_id = tx GROUP BY currency HAVING sum(amount) <> 0)
        THEN RAISE EXCEPTION 'unbalanced posted transaction'; END IF;
      ELSIF state = 'draft' AND EXISTS (SELECT 1 FROM postings WHERE transaction_id = tx) THEN
        RAISE EXCEPTION 'draft cannot have postings';
      END IF;
      RETURN NULL;
    END $$;
    CREATE CONSTRAINT TRIGGER balance_transactions AFTER INSERT OR UPDATE ON transactions
      DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION kc_check_balance();
    CREATE CONSTRAINT TRIGGER balance_postings AFTER INSERT OR UPDATE OR DELETE ON postings
      DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION kc_check_balance();
    """)


def downgrade():
    op.execute("""DROP TRIGGER balance_postings ON postings; DROP TRIGGER balance_transactions ON transactions;
                DROP TRIGGER posting_scope ON postings; DROP FUNCTION kc_check_balance(); DROP FUNCTION kc_check_posting_scope();""")
