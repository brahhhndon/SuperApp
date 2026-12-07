import { splitSteps } from '../utils.js';

export default function InstructionSteps({ instructions }) {
  const steps = splitSteps(instructions);
  if (!steps.length) return null;
  return (
    <ol className="steplist">
      {steps.map((step, i) => (
        <li className="step-item" key={i}>
          <span className="step-num">{i + 1}</span>
          <span className="step-text">{step}</span>
        </li>
      ))}
    </ol>
  );
}
