// Type shim for @mono.co/connect.js@2.2.0 (no first-party .d.ts shipped).
// Reference: https://github.com/withmono/connect.js
declare module "@mono.co/connect.js" {
  export type MonoScope = "auth" | "reauth" | "payments";

  export type MonoEventName =
    | "OPENED"
    | "EXIT"
    | "INSTITUTION_SELECTED"
    | "AUTH_METHOD_SWITCHED"
    | "SUBMIT_CREDENTIALS"
    | "ACCOUNT_LINKED"
    | "ACCOUNT_SELECTED"
    | "ERROR";

  export interface MonoCustomerNew {
    name: string;
    email: string;
    identity?: { type: "bvn" | "nin"; number: string };
  }
  export interface MonoCustomerExisting {
    id: string;
  }
  export type MonoCustomer = MonoCustomerNew | MonoCustomerExisting;

  export interface MonoAuthSuccess {
    code: string;
  }

  export interface MonoConnectOptions {
    key: string;
    scope?: MonoScope;
    data?: { customer?: MonoCustomer };
    reference?: string;
    onSuccess?: (data: MonoAuthSuccess) => void;
    onClose?: () => void;
    onLoad?: () => void;
    onEvent?: (eventName: MonoEventName, data: unknown) => void;
  }

  export default class Connect {
    constructor(options: MonoConnectOptions);
    setup(config?: Partial<MonoConnectOptions>): void;
    open(): void;
    close(): void;
    reauthorise(accountId: string): void;
  }
}
