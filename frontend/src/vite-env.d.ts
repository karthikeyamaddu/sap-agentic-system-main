/// <reference types="vite/client" />

// Allow CSS module imports in TypeScript
declare module '*.css' {
  const content: string;
  export default content;
}

// Allow SVG imports
declare module '*.svg' {
  const src: string;
  export default src;
}

// Allow PNG imports
declare module '*.png' {
  const src: string;
  export default src;
}
