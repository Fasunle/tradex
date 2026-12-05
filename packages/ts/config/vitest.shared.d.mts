export declare const coverageThresholds: {
  lines: number;
  branches: number;
  functions: number;
  statements: number;
};

export declare const coverageDefaults: {
  provider: "v8";
  reporter: string[];
  thresholds: typeof coverageThresholds;
};
