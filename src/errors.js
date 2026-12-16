/**
 * One error type, so every failure reaches the browser the same shape.
 *
 * The UI branches on `code`, never on the message: prose gets rewritten,
 * codes do not. Anything thrown that is not an AppError is a bug, and is
 * reported as a 500 with no internals attached.
 */
export class AppError extends Error {
  constructor(status, code, message, details = {}) {
    super(message);
    this.name = "AppError";
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

export const badRequest = (message, details) => new AppError(422, "VALIDATION_ERROR", message, details);
export const notFound = (message = "Not found") => new AppError(404, "NOT_FOUND", message);
export const unauthorized = (message) => new AppError(401, "UNAUTHENTICATED", message);
export const conflict = (message) => new AppError(409, "WORKFLOW_STATE", message);
