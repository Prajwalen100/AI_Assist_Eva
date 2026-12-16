/**
 * The audit trail. Append-only, and written in the same transaction as the
 * change it describes, so there is no state the log does not account for.
 */
export function record(tx, { collegeId, actorId, action, entity, entityId, summary, before, after }) {
  return tx`
    insert into audit_log ${tx({
      college_id: collegeId,
      actor_id: actorId,
      action,
      entity,
      entity_id: entityId,
      summary: summary ?? "",
      before_state: before ? tx.json(before) : null,
      after_state: after ? tx.json(after) : null,
    })}
  `;
}
